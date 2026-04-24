import json
import re
from datetime import datetime
from urllib.parse import urlparse, urljoin
import requests

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

COMMON_PORTS_INFO = {
    21: "FTP", 22: "SSH", 23: "Telnet", 25: "SMTP", 53: "DNS",
    80: "HTTP", 110: "POP3", 143: "IMAP", 443: "HTTPS", 445: "SMB",
    993: "IMAPS", 995: "POP3S", 1433: "MSSQL", 3306: "MySQL", 3389: "RDP",
    5432: "PostgreSQL", 5900: "VNC", 6379: "Redis", 8080: "HTTP-Alt", 27017: "MongoDB"
}

ADMIN_PATHS = [
    "/admin", "/administrator", "/wp-admin", "/wp-login.php", "/cpanel",
    "/phpmyadmin", "/login", "/signin", "/dashboard", "/panel"
]

SENSITIVE_PATHS = [
    "/.env", "/.git/config", "/web.config", "/robots.txt", "/phpinfo.php",
    "/config.php", "/wp-config.php", "/.htaccess", "/backup.sql", "/database.sql"
]

TECH_SIGNATURES = {
    "WordPress": ["wp-content", "wp-includes", "wp-json"],
    "Laravel": ["laravel", "csrf-token"],
    "Django": ["csrfmiddlewaretoken", "django"],
    "React": ["react", "_next"],
    "PHP": ["phpsessid", ".php"],
    "Nginx": ["nginx"],
    "Apache": ["apache"],
}

WAF_SIGNATURES = {
    "Cloudflare": ["cf-ray", "cloudflare"],
    "AWS WAF": ["awswaf"],
    "Sucuri": ["sucuri"],
    "Imperva": ["imperva"],
}

SECURITY_HEADERS = [
    "Strict-Transport-Security",
    "Content-Security-Policy",
    "X-Frame-Options",
    "X-Content-Type-Options",
    "Referrer-Policy",
]

def check_path(base_url, path, session):
    try:
        url = urljoin(base_url, path)
        r = session.head(url, timeout=5, allow_redirects=False)
        return {"path": path, "status": r.status_code, "size": r.headers.get("Content-Length", "0")}
    except:
        return None

def detect_technologies(response_text, headers):
    found = []
    combined = response_text.lower() + " " + " ".join([f"{k}: {v}".lower() for k, v in headers.items()])
    for tech, sigs in TECH_SIGNATURES.items():
        for sig in sigs:
            if sig.lower() in combined:
                found.append(tech)
                break
    return list(set(found))

def detect_waf(headers):
    found = []
    combined = " ".join([f"{k}: {v}".lower() for k, v in headers.items()])
    for waf, sigs in WAF_SIGNATURES.items():
        for sig in sigs:
            if sig.lower() in combined:
                found.append(waf)
                break
    return list(set(found))

def check_security_headers(headers):
    results = {}
    for header in SECURITY_HEADERS:
        val = headers.get(header)
        if val:
            results[header] = {"status": "موجود ✅", "value": val}
        else:
            results[header] = {"status": "مفقود ❌", "value": "يجب إضافته"}
    return results

def check_info_disclosure(headers):
    issues = []
    server = headers.get("Server", "")
    if server and "/" in server:
        issues.append(f"إصدار السيرفر مكشوف: {server}")
    powered = headers.get("X-Powered-By", "")
    if powered:
        issues.append(f"تقنية مكشوفة: {powered}")
    return issues

def analyze_html(html):
    findings = []
    forms = re.findall(r'<form[^>]*>(.*?)</form>', html, re.DOTALL | re.IGNORECASE)
    for form in forms:
        if 'type="password"' in form.lower():
            if 'csrf' not in form.lower() and 'token' not in form.lower():
                findings.append("نموذج تسجيل دخول بدون CSRF Token")
    emails = re.findall(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}', html)
    if emails:
        findings.append(f"بريد إلكتروني مكشوف: {', '.join(set(emails[:3]))}")
    return findings

def full_scan(url):
    if not url.startswith("http"):
        url = "https://" + url
    parsed = urlparse(url)
    host = parsed.netloc or parsed.path.split("/")[0]
    base_url = f"{parsed.scheme}://{host}"
    
    report = {
        "target": url,
        "host": host,
        "scan_time": datetime.now().isoformat(),
        "status": None,
        "server": "",
        "open_ports": [],
        "ssl_info": {},
        "security_headers": {},
        "technologies": [],
        "waf": [],
        "admin_panels": [],
        "sensitive_files": [],
        "html_findings": [],
        "info_disclosure": [],
        "all_issues": [],
        "risk_score": 0,
    }
    
    session = requests.Session()
    session.headers.update({"User-Agent": UA})
    
    try:
        r = session.get(url, timeout=15, allow_redirects=True, verify=False)
        report["status"] = r.status_code
        report["server"] = r.headers.get("Server", "مخفي")
    except Exception as e:
        report["all_issues"].append(f"فشل الاتصال: {str(e)[:50]}")
        return report
    
    report["security_headers"] = check_security_headers(r.headers)
    missing_headers = sum(1 for v in report["security_headers"].values() if "مفقود" in v["status"])
    report["risk_score"] += missing_headers * 5
    
    report["info_disclosure"] = check_info_disclosure(r.headers)
    report["risk_score"] += len(report["info_disclosure"]) * 8
    
    report["technologies"] = detect_technologies(r.text, r.headers)
    report["waf"] = detect_waf(r.headers)
    
    report["html_findings"] = analyze_html(r.text)
    report["risk_score"] += len(report["html_findings"]) * 7
    
    if parsed.scheme != "https":
        report["ssl_info"] = {"valid": False, "issues": ["الموقع لا يستخدم HTTPS!"]}
        report["risk_score"] += 25
    else:
        report["ssl_info"] = {"valid": True, "issues": []}
    
    for path in ADMIN_PATHS[:10]:
        result = check_path(base_url, path, session)
        if result and result["status"] in [200, 301, 302]:
            report["admin_panels"].append(result)
    
    report["risk_score"] += len([a for a in report["admin_panels"] if a["status"] == 200]) * 12
    
    for path in SENSITIVE_PATHS[:10]:
        result = check_path(base_url, path, session)
        if result and result["status"] == 200:
            report["sensitive_files"].append(result)
    
    critical_files = [f for f in report["sensitive_files"] if any(x in f["path"] for x in [".env", ".git", "config", "backup", ".sql"])]
    report["risk_score"] += len(critical_files) * 20
    
    report["all_issues"] = []
    for v in report["security_headers"].values():
        if "مفقود" in v["status"]:
            report["all_issues"].append(v["value"])
    report["all_issues"].extend(report["info_disclosure"])
    report["all_issues"].extend(report["html_findings"])
    
    report["risk_score"] = min(100, report["risk_score"])
    
    return report

def format_scan_report(report):
    risk = report["risk_score"]
    if risk >= 80:
        risk_label = "🔴 حرج جداً"
        risk_bar = "🟥🟥🟥🟥🟥🟥🟥🟥🟥🟥"
    elif risk >= 60:
        risk_label = "🟠 عالي"
        risk_bar = "🟧🟧🟧🟧🟧🟧🟧⬜⬜⬜"
    elif risk >= 40:
        risk_label = "🟡 متوسط"
        risk_bar = "🟨🟨🟨🟨🟨⬜⬜⬜⬜⬜"
    elif risk >= 20:
        risk_label = "🟢 منخفض"
        risk_bar = "🟩🟩🟩⬜⬜⬜⬜⬜⬜⬜"
    else:
        risk_label = "🔵 آمن"
        risk_bar = "🟦⬜⬜⬜⬜⬜⬜⬜⬜⬜"
    
    parts = []
    parts.append(
        f"🔍 تقرير الفحص الأمني الشامل\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🌐 الهدف: {report['target']}\n"
        f"📡 الحالة: {report['status']}\n"
        f"🖥️ السيرفر: {report['server']}\n"
        f"⏰ وقت الفحص: {report['scan_time'][:19]}\n\n"
        f"⚡ درجة الخطورة: {risk}/100\n"
        f"{risk_bar}\n"
        f"📊 التقييم: {risk_label}"
    )
    
    if report["technologies"]:
        parts.append(f"\n\n🛠️ التقنيات المكتشفة\n┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈\n🔹 " + "\n🔹 ".join(report["technologies"]))
    
    if report["waf"]:
        parts.append(f"\n\n🛡️ جدار الحماية (WAF)\n┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈\n🔰 " + "\n🔰 ".join(report["waf"]))
    
    return "".join(parts)

def format_scan_report_part2(report):
    parts = []
    
    sec_headers = report["security_headers"]
    if sec_headers:
        headers_txt = ""
        for h, info in sec_headers.items():
            headers_txt += f"\n{'✅' if 'موجود' in info['status'] else '❌'} {h}"
        parts.append(f"🛡️ هيدرات الأمان\n┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈{headers_txt}")
    
    if report["admin_panels"]:
        admin_txt = ""
        for a in report["admin_panels"][:10]:
            admin_txt += f"\n🔴 {a['path']} → مفتوح ({a['status']})"
        parts.append(f"\n\n🚪 لوحات الإدارة ({len(report['admin_panels'])})\n┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈{admin_txt}")
    
    if report["sensitive_files"]:
        files_txt = ""
        for f in report["sensitive_files"][:10]:
            files_txt += f"\n🔴 {f['path']} → مكشوف ({f['status']})"
        parts.append(f"\n\n📁 ملفات حساسة ({len(report['sensitive_files'])})\n┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈{files_txt}")
    
    issues = report["all_issues"]
    if issues:
        issues_txt = ""
        for i, issue in enumerate(issues[:20], 1):
            issues_txt += f"\n{i}. {issue}"
        parts.append(f"\n\n⚠️ المشاكل المكتشفة ({len(issues)})\n┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈{issues_txt}")
    
    return "".join(parts) if parts else "لا توجد تفاصيل إضافية"

def build_ai_prompt(report):
    prompt = f"""تقرير فحص أمني للموقع: {report['target']}
درجة الخطورة: {report['risk_score']}/100
السيرفر: {report['server']}
التقنيات: {', '.join(report['technologies'])}

هيدرات أمان مفقودة: {', '.join([h for h, v in report['security_headers'].items() if 'مفقود' in v['status']])}
لوحات إدارة مكتشفة: {len(report['admin_panels'])}
ملفات حساسة: {len(report['sensitive_files'])}
المشاكل: {len(report['all_issues'])}

المطلوب: اكتب تقرير أمني مفصّل بالعربية يشمل:
1. ملخص تنفيذي
2. الثغرات الحرجة بالتفصيل
3. خطوات الإصلاح لكل مشكلة
4. تقييم شامل ونصائح

استخدم إيموجي واجعل التقرير احترافي."""
    return prompt

def generate_pdf_report(report, output_path=None):
    return None
