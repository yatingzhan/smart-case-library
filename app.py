"""智能案例库后端服务 - 支持 Kimi / 豆包 AI 大模型"""
import os
import json
import sqlite3
import datetime
import re
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import urllib.request
import urllib.parse

app = Flask(__name__, static_folder='static', template_folder='templates')
CORS(app)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, 'cases.db')
CONFIG_PATH = os.path.join(BASE_DIR, 'config.json')


# ============ 配置管理 ============

def load_config():
    """加载配置文件，不存在则创建默认配置；环境变量优先级更高"""
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
            config = json.load(f)
    else:
        config = {
            "ai_provider": "",
            "kimi_api_key": "",
            "doubao_api_key": "",
            "doubao_model": "doubao-pro-32k"
        }
    
    # 环境变量覆盖（Render 部署时使用）
    env_provider = os.environ.get('AI_PROVIDER', '')
    if env_provider:
        config['ai_provider'] = env_provider
    env_kimi_key = os.environ.get('KIMI_API_KEY', '')
    if env_kimi_key:
        config['kimi_api_key'] = env_kimi_key
    env_doubao_key = os.environ.get('DOUBAO_API_KEY', '')
    if env_doubao_key:
        config['doubao_api_key'] = env_doubao_key
    env_doubao_model = os.environ.get('DOUBAO_MODEL', '')
    if env_doubao_model:
        config['doubao_model'] = env_doubao_model
    
    return config


def save_config(config):
    with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


# ============ AI 大模型调用 ============

def call_kimi_api(api_key, messages):
    """调用 Kimi (Moonshot) API，带 429 重试"""
    req_data = json.dumps({
        "model": "moonshot-v1-8k",
        "messages": messages,
        "temperature": 0.3
    }).encode('utf-8')
    
    last_error = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(
                "https://api.moonshot.cn/v1/chat/completions",
                data=req_data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}"
                },
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                result = json.loads(resp.read().decode('utf-8'))
            return result["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as e:
            last_error = e
            if e.code == 429 and attempt < 2:
                import time
                wait = (attempt + 1) * 5
                print(f"[Kimi] 429 限流，{wait}秒后重试 (第{attempt+1}次)...")
                time.sleep(wait)
            else:
                raise
    raise last_error


def call_doubao_api(api_key, model, messages):
    """调用豆包 (Volcengine Ark) API"""
    req_data = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.3
    }).encode('utf-8')
    req = urllib.request.Request(
        "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
        data=req_data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}"
        },
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        result = json.loads(resp.read().decode('utf-8'))
    return result["choices"][0]["message"]["content"]


def call_ai(problem_desc, similar_cases_text=""):
    """统一的 AI 调用入口，根据配置选择 Kimi 或豆包"""
    config = load_config()
    provider = config.get("ai_provider", "")

    system_prompt = """你是一个资深技术专家的助手，帮助分析和解决工作中遇到的技术问题。
请根据用户描述的问题，结合案例库中的相似案例（如有），给出专业、结构化、可操作的分析报告。

报告格式要求：
1. 【问题分析】— 简要分析问题的可能原因
2. 【解决方案】— 给出具体、可操作的解决步骤（至少3步）
3. 【预防措施】— 如何避免类似问题再次发生
4. 【参考方向】— 建议进一步查阅的资料或工具

请使用中文回答，内容要具体、专业、有实操性。不要只给笼统的建议。"""

    user_prompt = f"我遇到的技术问题：{problem_desc}"
    if similar_cases_text:
        user_prompt += f"\n\n案例库中的相关历史案例供参考：\n{similar_cases_text}"
    user_prompt += "\n\n请给出详细的分析报告。"

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt}
    ]

    api_key = config.get("kimi_api_key", "") if provider == "kimi" else config.get("doubao_api_key", "")

    if provider == "kimi":
        return call_kimi_api(api_key, messages)
    elif provider == "doubao":
        return call_doubao_api(api_key, config.get("doubao_model", "doubao-pro-32k"), messages)
    else:
        raise Exception("AI 服务未配置")


def get_similar_cases_text(problem_desc):
    """从案例库搜索相似案例并格式化为文本"""
    conn = get_db()
    kw = '%' + problem_desc + '%'
    rows = conn.execute(
        """SELECT id, title, category, problem, root_cause, solution, tech_stack 
           FROM cases 
           WHERE title LIKE ? OR problem LIKE ? OR root_cause LIKE ? OR solution LIKE ? 
           ORDER BY updated_at DESC LIMIT 5""",
        [kw]*4
    ).fetchall()
    conn.close()
    if not rows:
        return "", []
    cases = [dict(r) for r in rows]
    text_parts = []
    for i, c in enumerate(cases, 1):
        text_parts.append(
            f"案例{i}：{c.get('title','')}\n"
            f"  分类：{c.get('category','')}\n"
            f"  问题：{c.get('problem','')}\n"
            f"  方案：{c.get('solution','')[:300]}"
        )
    return "\n\n".join(text_parts), cases


def ai_analyze_case(problem_desc):
    """智能分析：优先使用大模型，兜底使用关键词匹配"""
    # 搜索案例库中的相似案例
    similar_text, similar_cases = get_similar_cases_text(problem_desc)

    config = load_config()
    provider = config.get("ai_provider", "")

    # 尝试用大模型分析
    ai_analysis = None
    ai_error = None
    if provider:
        try:
            ai_analysis = call_ai(problem_desc, similar_text)
        except Exception as e:
            ai_error = str(e)

    # 组装结果
    result = {
        "similar_cases": similar_cases,
        "provider": provider,
        "ai_enabled": bool(provider),
        "ai_analysis": ai_analysis,
        "ai_error": ai_error,
    }

    # 如果没有 AI，生成离线兜底分析
    if not ai_analysis:
        result["fallback_analysis"] = generate_fallback_analysis(problem_desc, similar_cases)
        result["analysis"] = result["fallback_analysis"]
    else:
        result["analysis"] = ai_analysis

    return result


def generate_fallback_analysis(problem_desc, similar_cases):
    """离线关键词匹配（兜底方案）"""
    lines = []
    lines.append(">>> 离线分析模式（未配置 AI 大模型）")
    lines.append("")

    if similar_cases:
        lines.append(f">>> 案例库中找到 {len(similar_cases)} 条相关案例：")
        for i, c in enumerate(similar_cases, 1):
            lines.append(f"  {i}. [{c.get('category','')}] {c.get('title','')}")
            sol = (c.get('solution','') or '').replace('\n', '\n     ')
            lines.append(f"     方案：{sol[:200]}")
    else:
        lines.append(">>> 案例库中暂无匹配案例，建议解决后录入")

    lines.append("")
    lines.append(">>> 关键词建议：")
    keywords_map = {
        '超时': '• 检查超时配置 → 增加重试+退避 → 添加熔断 → 优化下游响应时间',
        '内存': '• 检查内存泄漏(ThreadLocal/静态集合) → 调整JVM参数 → 容器Limit配置',
        '死锁': '• 统一加锁顺序 → 缩短事务 → 乐观锁 → 分布式锁',
        '缓存': '• 布隆过滤器防穿透 → 缓存空值 → 热点key不过期 → 限流',
        '数据库': '• 检查索引/慢查询 → 连接池配置 → 读写分离 → 分库分表',
        '部署': '• 检查配置/环境变量 → 容器健康检查 → 蓝绿部署 → 回滚方案',
        '安全': '• 安全扫描 → 依赖漏洞检查 → 输入校验 → 权限最小化',
        '前端': '• 控制台报错 → 资源加载 → 打包配置 → Sentry监控',
        '网络': '• DNS/防火墙/负载均衡 → ping/traceroute → 带宽瓶颈',
        '并发': '• 连接池上限 → 线程池配置 → 队列积压 → 分布式锁',
    }
    matched = False
    for kw, suggestion in keywords_map.items():
        if kw in problem_desc.lower():
            lines.append(suggestion)
            matched = True
    if not matched:
        lines.append("• 查看完整日志，定位具体错误堆栈")
        lines.append("• 检查最近变更（代码发布、配置修改、依赖升级）")
        lines.append("• 官方文档 / GitHub Issues / Stack Overflow 搜索")
        lines.append("• 解决后记得录入案例库！")

    lines.append("")
    lines.append(">>> 提示：配置 Kimi 或豆包 API Key 可获得 AI 深度分析。")

    return '\n'.join(lines)


# ============ 数据库 ============

def init_db():
    is_new = not os.path.exists(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            category TEXT,
            problem TEXT,
            root_cause TEXT,
            solution TEXT,
            tech_stack TEXT,
            occurred_at TEXT,
            handlers TEXT,
            ref_links TEXT,
            created_at TEXT,
            updated_at TEXT
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS case_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id INTEGER,
            helpful INTEGER,
            comment TEXT,
            created_at TEXT
        )
    """)
    if not is_new:
        conn.close()
        return
    examples = [
        ('API网关超时导致服务不可用', '性能',
         '生产环境API网关在高峰期出现大量超时，导致下游服务无法正常调用，影响用户下单流程。',
         '网关默认超时时间设置过短（1s），而下游服务在高峰期的P99响应时间达到3s。',
         '1. 将网关超时时间调整为5s；\n2. 对下游服务添加缓存层；\n3. 增加网关熔断机制；\n4. 添加监控告警。',
         'Nginx, Spring Boot, Redis', '2025-08-15', '张三,李四', ''),
        ('数据库死锁导致订单重复提交', '数据一致性',
         '用户下单时偶发重复扣款，排查发现数据库死锁导致事务回滚后重试触发重复操作。',
         '订单表和用户表在事务中以不同顺序加锁导致死锁，重试无幂等校验。',
         '1. 统一数据库操作顺序；\n2. 重试加入幂等校验(request_id)；\n3. 分布式锁保证唯一性；\n4. 死锁监控告警。',
         'MySQL, Java, Spring', '2025-06-20', '王五', ''),
        ('Docker容器内存泄漏导致节点宕机', '部署运维',
         'K8s节点内存持续升高触发OOM Killer，该节点所有Pod被驱逐。',
         'ThreadLocal缓存未清理，每个请求泄漏约2MB，一周后内存耗尽。',
         '1. finally块中调用ThreadLocal.remove()；\n2. JVM: -XX:+HeapDumpOnOutOfMemoryError；\n3. K8s配置resources.limits；\n4. 容器内存监控。',
         'Docker, K8s, JVM', '2025-11-03', '赵六,钱七', ''),
        ('Redis缓存穿透导致数据库压力过大', '性能',
         '活动期间大量查询不存在的数据绕过Redis直打数据库，CPU飙至100%。',
         '恶意攻击/业务bug查询不存在key，Redis无缓存全部转发到DB。',
         '1. 缓存空值(TTL设短)；\n2. 布隆过滤器过滤；\n3. 接口参数校验；\n4. IP维度限流。',
         'Redis, MySQL, Spring Boot', '2025-09-18', '孙八', ''),
        ('前端页面白屏JS加载失败', '前端',
         '部分用户打开页面白屏，控制台报"Loading chunk xxx failed"。',
         '发布后旧HTML引用已删除的JS chunk，懒加载文件在部署时被清理。',
         '1. chunk加载失败时触发刷新；\n2. 部署保留旧static文件24h；\n3. 用contenthash替代chunkhash；\n4. Sentry监控。',
         'Vue.js, Webpack, Nginx', '2025-07-22', '周九,吴十', ''),
    ]
    now = datetime.datetime.now().isoformat()
    sql = """INSERT INTO cases (title,category,problem,root_cause,solution,tech_stack,occurred_at,handlers,ref_links,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)"""
    for ex in examples:
        c.execute(sql, (*ex, now, now))
    conn.commit()
    conn.close()
    print("[DB] 数据库初始化完成")


init_db()


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# ============ API 路由 ============

@app.route('/')
def index():
    return send_from_directory('static', 'index.html')


@app.route('/api/cases', methods=['GET'])
def list_cases():
    conn = get_db()
    category = request.args.get('category', '')
    keyword = request.args.get('keyword', '')
    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 10))
    sql = 'SELECT * FROM cases WHERE 1=1'
    params = []
    if category:
        sql += ' AND category = ?'
        params.append(category)
    if keyword:
        sql += ' AND (title LIKE ? OR problem LIKE ? OR tech_stack LIKE ?)'
        kw = '%' + keyword + '%'
        params.extend([kw, kw, kw])
    sql += ' ORDER BY updated_at DESC LIMIT ? OFFSET ?'
    params.extend([per_page, (page - 1) * per_page])
    rows = conn.execute(sql, params).fetchall()
    total = conn.execute('SELECT COUNT(*) FROM cases').fetchone()[0]
    conn.close()
    return jsonify({
        "cases": [dict(r) for r in rows],
        "total": total, "page": page, "per_page": per_page
    })


@app.route('/api/cases/<int:case_id>', methods=['GET'])
def get_case(case_id):
    conn = get_db()
    row = conn.execute('SELECT * FROM cases WHERE id=?', (case_id,)).fetchone()
    conn.close()
    if not row:
        return jsonify({"error": "案例不存在"}), 404
    return jsonify(dict(row))


@app.route('/api/cases', methods=['POST'])
def create_case():
    data = request.json
    now = datetime.datetime.now().isoformat()
    conn = get_db()
    c = conn.cursor()
    c.execute(
        """INSERT INTO cases (title,category,problem,root_cause,solution,tech_stack,occurred_at,handlers,ref_links,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (data.get('title',''), data.get('category',''), data.get('problem',''),
         data.get('root_cause',''), data.get('solution',''), data.get('tech_stack',''),
         data.get('occurred_at',''), data.get('handlers',''), data.get('ref_links',''), now, now)
    )
    conn.commit()
    case_id = c.lastrowid
    conn.close()
    return jsonify({"id": case_id, "message": "创建成功"})


@app.route('/api/cases/<int:case_id>', methods=['PUT'])
def update_case(case_id):
    data = request.json
    now = datetime.datetime.now().isoformat()
    conn = get_db()
    conn.execute(
        """UPDATE cases SET title=?,category=?,problem=?,root_cause=?,solution=?,tech_stack=?,occurred_at=?,handlers=?,ref_links=?,updated_at=? WHERE id=?""",
        (data.get('title',''), data.get('category',''), data.get('problem',''),
         data.get('root_cause',''), data.get('solution',''), data.get('tech_stack',''),
         data.get('occurred_at',''), data.get('handlers',''), data.get('ref_links',''), now, case_id)
    )
    conn.commit()
    conn.close()
    return jsonify({"message": "更新成功"})


@app.route('/api/cases/<int:case_id>', methods=['DELETE'])
def delete_case(case_id):
    conn = get_db()
    conn.execute('DELETE FROM cases WHERE id=?', (case_id,))
    conn.commit()
    conn.close()
    return jsonify({"message": "删除成功"})


@app.route('/api/categories', methods=['GET'])
def get_categories():
    conn = get_db()
    rows = conn.execute('SELECT DISTINCT category, COUNT(*) as cnt FROM cases GROUP BY category').fetchall()
    conn.close()
    return jsonify([{"name": r['category'], "count": r['cnt']} for r in rows])


@app.route('/api/search', methods=['GET'])
def search():
    query = request.args.get('q', '')
    if not query:
        return jsonify({"local_results": []})
    conn = get_db()
    kw = '%' + query + '%'
    rows = conn.execute(
        """SELECT * FROM cases WHERE title LIKE ? OR problem LIKE ? OR root_cause LIKE ? OR solution LIKE ? OR tech_stack LIKE ? OR category LIKE ?""",
        [kw]*6
    ).fetchall()
    conn.close()
    return jsonify({"local_results": [dict(r) for r in rows]})


@app.route('/api/ai_analyze', methods=['POST'])
def api_ai_analyze():
    data = request.json
    problem = data.get('problem', '')
    if not problem.strip():
        return jsonify({"error": "请输入问题描述"}), 400
    result = ai_analyze_case(problem)
    return jsonify(result)


@app.route('/api/config', methods=['GET'])
def get_config():
    """获取当前 AI 配置（不返回完整 API Key，仅返回是否已配置）"""
    config = load_config()
    return jsonify({
        "ai_provider": config.get("ai_provider", ""),
        "has_kimi_key": bool(config.get("kimi_api_key", "")),
        "has_doubao_key": bool(config.get("doubao_api_key", "")),
        "doubao_model": config.get("doubao_model", "doubao-pro-32k"),
    })


@app.route('/api/config', methods=['POST'])
def update_config():
    """更新 AI 配置"""
    data = request.json
    config = load_config()

    provider = data.get('ai_provider', '')
    if provider and provider not in ('kimi', 'doubao'):
        return jsonify({"error": "不支持的 AI 服务商，请选择 kimi 或 doubao"}), 400

    config['ai_provider'] = provider

    if provider == 'kimi':
        key = data.get('kimi_api_key', '').strip()
        if key:
            config['kimi_api_key'] = key
    elif provider == 'doubao':
        key = data.get('doubao_api_key', '').strip()
        if key:
            config['doubao_api_key'] = key
        model = data.get('doubao_model', '').strip()
        if model:
            config['doubao_model'] = model

    save_config(config)

    # 检查 Key 是否有效
    has_key = False
    if provider == 'kimi':
        has_key = bool(config.get('kimi_api_key', ''))
    elif provider == 'doubao':
        has_key = bool(config.get('doubao_api_key', ''))

    return jsonify({
        "message": "配置已保存",
        "ai_provider": provider,
        "has_key": has_key,
        "has_kimi_key": bool(config.get("kimi_api_key", "")),
        "has_doubao_key": bool(config.get("doubao_api_key", "")),
        "need_test": has_key  # 有 Key 时提示前端可以测试
    })


@app.route('/api/test_connection', methods=['POST'])
def test_connection():
    """独立测试 AI API 连接"""
    config = load_config()
    provider = config.get("ai_provider", "")
    
    if not provider:
        return jsonify({"ok": False, "msg": "请先选择 AI 服务商并保存配置"})
    
    # 获取对应 Key
    api_key = config.get("kimi_api_key", "") if provider == "kimi" else config.get("doubao_api_key", "")
    
    if not api_key:
        return jsonify({"ok": False, "msg": f"请输入 {provider.upper()} 的 API Key 后再测试"})
    
    # 基本格式校验
    if len(api_key) < 10:
        return jsonify({"ok": False, "msg": "API Key 看起来太短，请检查是否正确"})
    
    try:
        if provider == "kimi":
            call_kimi_api(api_key, [{"role": "user", "content": "hi"}])
        else:
            call_doubao_api(api_key, config.get("doubao_model", "doubao-pro-32k"), [{"role": "user", "content": "hi"}])
        return jsonify({"ok": True, "msg": "连接成功！AI 服务已就绪。"})
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return jsonify({"ok": False, "msg": "认证失败（401）：API Key 无效或已过期，请检查后重试"})
        elif e.code == 403:
            return jsonify({"ok": False, "msg": "权限不足（403）：请确认账户余额充足且有 API 调用权限"})
        elif e.code == 429:
            return jsonify({"ok": False, "msg": "请求频率过高（429）：请稍后再试"})
        else:
            return jsonify({"ok": False, "msg": f"API 错误（{e.code}）：{e.reason}"})
    except Exception as e:
        return jsonify({"ok": False, "msg": f"连接失败：{str(e)[:200]}"})


@app.route('/api/feedback', methods=['POST'])
def add_feedback():
    data = request.json
    now = datetime.datetime.now().isoformat()
    conn = get_db()
    conn.execute(
        """INSERT INTO case_feedback (case_id,helpful,comment,created_at) VALUES (?,?,?,?)""",
        (data.get('case_id'), data.get('helpful'), data.get('comment', ''), now)
    )
    conn.commit()
    conn.close()
    return jsonify({"message": "感谢反馈！"})


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    print('=' * 50)
    print('  智能案例库启动中...')
    print(f'  浏览器访问: http://localhost:{port}')
    config = load_config()
    if config.get('ai_provider'):
        print(f'  AI 服务: {config["ai_provider"].upper()} (已配置)')
    else:
        print('  AI 服务: 未配置（点击页面右上角"AI设置"配置Kimi或豆包）')
    print('=' * 50)
    app.run(debug=False, port=port, host='0.0.0.0')
