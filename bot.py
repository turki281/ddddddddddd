import asyncio
import json
import os
import time
from datetime import datetime, timedelta
from urllib.parse import urlparse
import requests
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import Application, CallbackQueryHandler, ChatMemberHandler, CommandHandler, MessageHandler, filters
from config import (
    AI_CHAT_COST, AI_SCAN_COST, CHANNEL_ID, DAILY_REWARD, DEEPSEEK_API_KEY,
    DEEPSEEK_MODEL, DEEPSEEK_URL, GROUP_ID, LEVELS, OWNER_ID, REMOVE_VULN_COST,
    SHOP_POINTS_PRICE, SHOP_T1_PRICE, TITLES, TOKEN,
)
from db import (
    add_notification, add_points, add_t1, clear_ai_history, execute,
    get_ai_history, get_user, init_db, query, record_purchase, save_ai_message,
    set_badges, set_current_title, set_titles,
)
from scanner import (
    build_ai_prompt, format_scan_report, format_scan_report_part2,
    full_scan, generate_pdf_report,
)

HEADER = "╔══════════════════════════╗"
FOOTER = "╚══════════════════════════╝"
DIVIDER = "┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈"
LINE = "━━━━━━━━━━━━━━━━━━━━━━━━━━━"

def is_owner(uid):
    return uid == OWNER_ID

def is_banned(uid):
    return int(get_user(uid)["banned"]) == 1

def level_info(points):
    for lvl in sorted(LEVELS.keys(), reverse=True):
        if points >= LEVELS[lvl]["min"]:
            return LEVELS[lvl]
    return LEVELS[1]

def level_bar(points):
    info = level_info(points)
    progress = min(100, int((points - info["min"]) / max(1, info["max"] - info["min"]) * 100))
    filled = progress // 10
    bar = "▓" * filled + "░" * (10 - filled)
    return f"「{bar}」 {progress}%"

def get_title(uid):
    u = get_user(uid)
    t = u.get("current_title") or ""
    if t and t in TITLES:
        return TITLES[t] + " " + t
    lvl = level_info(u["points"])
    return lvl["emoji"] + " " + lvl["name"]

def assign_titles(uid):
    u = get_user(uid)
    titles = json.loads(u.get("titles") or "[]")
    changed = False
    pts = u["points"]
    av = u["approved_vulns"]
    ti = u["total_invites"]
    if pts >= 50 and "مبتدئ" not in titles:
        titles.append("مبتدئ")
        changed = True
    if pts >= 200 and "متعلم" not in titles:
        titles.append("متعلم")
        changed = True
    if av >= 3 and "ممارس" not in titles:
        titles.append("ممارس")
        changed = True
    if av >= 10 and "محلل" not in titles:
        titles.append("محلل")
        changed = True
    if av >= 25 and "خبير" not in titles:
        titles.append("خبير")
        changed = True
    if av >= 50 and "أسطورة" not in titles:
        titles.append("أسطورة")
        changed = True
    if av >= 100 and ti >= 50 and "ملك الثغرات" not in titles:
        titles.append("ملك الثغرات")
        changed = True
    if changed:
        set_titles(uid, list(dict.fromkeys(titles)))
        if not u.get("current_title"):
            set_current_title(uid, titles[-1])
        add_notification(uid, "🎖️ حصلت على لقب جديد!")

def home_kb(uid):
    rows = [
        [InlineKeyboardButton("🔴 إضافة ثغرة", callback_data="add_vuln")],
        [
            InlineKeyboardButton("📂 تصفح الثغرات", callback_data="browse"),
            InlineKeyboardButton("⭐ المفضلة", callback_data="favorites"),
        ],
        [
            InlineKeyboardButton("👤 ملفي الشخصي", callback_data="profile"),
            InlineKeyboardButton("🏆 المتصدرين", callback_data="leaders"),
        ],
        [
            InlineKeyboardButton("🎁 المكافأة اليومية", callback_data="daily"),
            InlineKeyboardButton("🛒 المتجر", callback_data="shop"),
        ],
        [
            InlineKeyboardButton("💬 محادثة AI (1 نقطة/رسالة)", callback_data="ai_help"),
        ],
        [
            InlineKeyboardButton(f"🔍 فحص أمني شامل ({AI_SCAN_COST} نقطة)", callback_data="ai_scan"),
        ],
        [
            InlineKeyboardButton("💰 شراء نقاط", callback_data="buy_points"),
            InlineKeyboardButton("🪙 شراء T1", callback_data="buy_t1"),
        ],
        [
            InlineKeyboardButton("🔔 الإشعارات", callback_data="notifs"),
            InlineKeyboardButton("🏅 ألقابي", callback_data="my_titles"),
        ],
        [
            InlineKeyboardButton("📩 اقتراح", callback_data="suggest"),
            InlineKeyboardButton("🔗 رابط الدعوة", callback_data="referral"),
        ],
    ]
    if is_owner(uid):
        rows.append([InlineKeyboardButton("⚙️ لوحة التحكم", callback_data="admin")])
    return InlineKeyboardMarkup(rows)

def back_kb():
    return InlineKeyboardMarkup([[InlineKeyboardButton("🏠 الرئيسية", callback_data="home")]])

def back_admin_kb():
    return InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ لوحة التحكم", callback_data="admin")]])

def forced_sub_kb():
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("📢 القناة", url=f"https://t.me/{CHANNEL_ID.replace('@', '')}"),
                InlineKeyboardButton("💬 المجموعة", url=f"https://t.me/{GROUP_ID.replace('@', '')}"),
            ],
            [InlineKeyboardButton("✅ تحقق من الاشتراك", callback_data="verify_sub")],
        ]
    )

async def check_subscription(context, uid):
    try:
        a = await context.bot.get_chat_member(CHANNEL_ID, uid)
        b = await context.bot.get_chat_member(GROUP_ID, uid)
        allowed = {"member", "administrator", "creator"}
        return a.status in allowed and b.status in allowed
    except Exception:
        return False

async def ensure_subscribed(update, context, uid):
    if is_owner(uid):
        return True
    ok = await check_subscription(context, uid)
    if ok:
        return True
    msg = (
        f"{HEADER}\n"
        "🔒 <b>يجب الاشتراك أولاً</b>\n"
        f"{DIVIDER}\n"
        "📢 اشترك في القناة والمجموعة\n"
        "ثم اضغط تحقق من الاشتراك ✅\n"
        f"{FOOTER}"
    )
    if update.message:
        await update.message.reply_text(msg, parse_mode=ParseMode.HTML, reply_markup=forced_sub_kb())
    elif update.callback_query:
        await update.callback_query.edit_message_text(msg, parse_mode=ParseMode.HTML, reply_markup=forced_sub_kb())
    return False

def ai_call(prompt, mode="help", user_id=None):
    if not DEEPSEEK_API_KEY:
        return None
    if mode == "help":
        system = "أنت 'مساعد t.one1 الذكي' - خبير سيبراني عالمي. تجيب بالعربية بدقة وتفصيل. في الأمن السيبراني: اشرح الثغرات مع CVE وpayloads وحماية. في البرمجة: اكتب كود نظيف مع شرح. استخدم إيموجي وتنسيق احترافي."
        max_tokens = 2500
    elif mode == "scan":
        system = "أنت محلل أمني خبير بخبرة 20 سنة في اختبار الاختراق. حلل النتائج وقدم تقرير مفصل جداً بالعربية. لكل ثغرة: CVE، طريقة الاستغلال مع أوامر وpayloads، خطوات الإصلاح مع كود. اكتب سيناريو هجوم كامل. اذكر أدوات مناسبة. استخدم إيموجي وتنسيق احترافي."
        max_tokens = 8000
    else:
        system = "أنت مساعد ذكي خبير. أجب بالعربية بتفصيل."
        max_tokens = 2000
    messages = [{"role": "system", "content": system}]
    if user_id and mode == "help":
        for r in reversed(get_ai_history(user_id, 12)):
            messages.append({"role": r["role"], "content": r["content"]})
    messages.append({"role": "user", "content": prompt[:8000]})
    body = {
        "model": DEEPSEEK_MODEL,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.8,
        "top_p": 0.95,
    }
    for attempt in range(3):
        try:
            r = requests.post(
                DEEPSEEK_URL,
                headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}", "Content-Type": "application/json"},
                json=body,
                timeout=120,
            )
            data = r.json()
            if "choices" not in data or not data["choices"]:
                return None
            text = data["choices"][0]["message"]["content"]
            if user_id and mode == "help":
                save_ai_message(user_id, "user", prompt[:500])
                save_ai_message(user_id, "assistant", text[:500])
            return text[:3900]
        except Exception:
            if attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
            return None
    return None

def organic_level(uid):
    u = get_user(uid)
    badges = json.loads(u["badges"] or "[]")
    awarded = json.loads(u.get("badges_awarded") or "[]")
    changed = False
    if u["total_invites"] >= 5 and "social_5" not in awarded:
        badges.append("🤝 اجتماعي")
        execute("UPDATE users SET points=points+20 WHERE user_id=?", (uid,))
        awarded.append("social_5")
        changed = True
    if u["approved_vulns"] >= 10 and "expert_10" not in awarded:
        badges.append("🧠 خبير")
        execute("UPDATE users SET points=points+50 WHERE user_id=?", (uid,))
        awarded.append("expert_10")
        changed = True
    if u["joined"]:
        days = (datetime.now() - datetime.fromisoformat(u["joined"])).days
        if days >= 30 and "loyal_30" not in awarded:
            badges.append("💜 وفي")
            execute("UPDATE users SET points=points+30 WHERE user_id=?", (uid,))
            awarded.append("loyal_30")
            changed = True
    views = query("SELECT COALESCE(SUM(views),0) AS v FROM vulnerabilities WHERE user_id=?", (uid,))[0]["v"]
    if views >= 100 and "famous_100" not in awarded:
        badges.append("⭐ مشهور")
        execute("UPDATE users SET points=points+40 WHERE user_id=?", (uid,))
        awarded.append("famous_100")
        changed = True
    if u["approved_vulns"] >= 25 and "hunter_25" not in awarded:
        badges.append("🎯 صياد")
        execute("UPDATE users SET points=points+60 WHERE user_id=?", (uid,))
        awarded.append("hunter_25")
        changed = True
    if u["approved_vulns"] >= 50 and "analyzer_50" not in awarded:
        badges.append("🔬 محلل")
        execute("UPDATE users SET points=points+100 WHERE user_id=?", (uid,))
        awarded.append("analyzer_50")
        changed = True
    if changed:
        execute(
            "UPDATE users SET badges=?, badges_awarded=? WHERE user_id=?",
            (json.dumps(list(dict.fromkeys(badges))), json.dumps(awarded), uid),
        )
        add_notification(uid, "🎊 حصلت على شارة جديدة!")
    assign_titles(uid)

async def start(update, context):
    u = update.effective_user
    uid = u.id
    username = u.username or u.first_name or "مستخدم"
    get_user(uid, username)
    execute("UPDATE users SET username=?, last_activity=? WHERE user_id=?", (username, datetime.now().isoformat(), uid))
    if is_banned(uid):
        await update.message.reply_text("🚫 حسابك محظور.")
        return
    if not await ensure_subscribed(update, context, uid):
        return
    if context.args and context.args[0].startswith("ref_"):
        try:
            ref = int(context.args[0].split("_")[1])
            if ref != uid and not query("SELECT 1 FROM referrals WHERE referrer_id=? AND referred_id=?", (ref, uid)):
                execute("INSERT INTO referrals (referrer_id,referred_id,created_at) VALUES (?,?,?)", (ref, uid, datetime.now().isoformat()))
                execute("UPDATE users SET total_invites=total_invites+1, points=points+10 WHERE user_id=?", (ref,))
                add_notification(ref, f"🎉 دعوة جديدة من @{username} (+10 نقاط)")
                organic_level(ref)
        except Exception:
            pass
    organic_level(uid)
    user = get_user(uid, username)
    badges = json.loads(user["badges"] or "[]")
    lvl = level_info(user["points"])
    bar = level_bar(user["points"])
    title = get_title(uid)
    txt = (
        f"🛡️ <b>سايبر t.one1</b> 🛡️\n"
        f"{LINE}\n\n"
        f"👋 <b>مرحباً يا</b> @{username}\n"
        f"🎖️ <b>{title}</b>\n\n"
        f"╭─── 📊 <b>معلوماتك</b> ───╮\n"
        f"│ 💰 النقاط: <code>{user['points']}</code>\n"
        f"│ 🪙 T1: <code>{user['t1_coins']}</code>\n"
        f"│ {lvl['emoji']} المستوى: {lvl['name']}\n"
        f"│ 📈 {bar}\n"
        f"╰──────────────────╯\n\n"
        f"🏅 الشارات: {' '.join(badges) if badges else 'لا يوجد بعد'}\n\n"
        f"💬 الدردشة: {AI_CHAT_COST} نقطة/رسالة\n"
        f"🔍 الفحص الأمني: {AI_SCAN_COST} نقطة\n"
        f"{LINE}"
    )
    await update.message.reply_text(txt, parse_mode=ParseMode.HTML, reply_markup=home_kb(uid))

async def chat_member_handler(update, context):
    member = update.my_chat_member or update.chat_member
    if not member:
        return
    new_status = member.new_chat_member.status if member.new_chat_member else None
    chat_type = member.chat.type if member.chat else None
    if chat_type in ("group", "supergroup", "channel") and new_status in ("member", "administrator"):
        if member.from_user and member.from_user.id != OWNER_ID:
            try:
                await context.bot.send_message(OWNER_ID, f"🚫 محاولة إضافة البوت:\n👤 {member.from_user.id} - @{member.from_user.username or 'unknown'}\n💬 {member.chat.title or 'Unknown'} ({member.chat.id})\n\nتم مغادرة المجموعة تلقائياً.")
                await context.bot.leave_chat(member.chat.id)
            except Exception:
                pass

async def callback_handler(update, context):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    username = q.from_user.username or q.from_user.first_name or "مستخدم"
    get_user(uid, username)
    if is_banned(uid):
        await q.answer("🚫 محظور", show_alert=True)
        return
    if q.data == "verify_sub":
        if await check_subscription(context, uid):
            u = get_user(uid, username)
            lvl = level_info(u["points"])
            txt = (f"✅ تم التحقق بنجاح!\n{DIVIDER}\n"
                f"💰 النقاط: <code>{u['points']}</code> │ 🪙 T1: <code>{u['t1_coins']}</code>\n"
                f"{lvl['emoji']} المستوى: {lvl['name']}\n{DIVIDER}")
            await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=home_kb(uid))
        else:
            await q.answer("❌ لم تشترك بعد!", show_alert=True)
        return
    if not await ensure_subscribed(update, context, uid):
        return
    if q.data == "home":
        context.user_data.clear()
        u = get_user(uid, username)
        lvl = level_info(u["points"])
        txt = (
            f"🏠 <b>القائمة الرئيسية</b>\n"
            f"{DIVIDER}\n"
            f"💰 النقاط: <code>{u['points']}</code> │ 🪙 T1: <code>{u['t1_coins']}</code>\n"
            f"{lvl['emoji']} المستوى: {lvl['name']}\n"
            f"{DIVIDER}"
        )
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=home_kb(uid))
        return
    if q.data == "add_vuln":
        context.user_data["adding"] = True
        context.user_data["v_step"] = 0
        context.user_data["v_data"] = {}
        txt = (
            f"🔴 <b>إضافة ثغرة جديدة</b>\n"
            f"{DIVIDER}\n\n"
            "📝 أرسل <b>اسم الثغرة</b>:\n\n"
            "<i>مثال: XSS في صفحة تسجيل الدخول</i>"
        )
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "browse":
        rows = query("SELECT id,name,vuln_type,username,views,severity FROM vulnerabilities WHERE status='approved' ORDER BY id DESC LIMIT 30")
        if not rows:
            await q.edit_message_text("📭 لا توجد ثغرات معتمدة حالياً.", reply_markup=back_kb())
            return
        severity_emoji = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢"}
        txt = f"📂 <b>الثغرات المعتمدة</b>\n{LINE}\n\n"
        for r in rows:
            s_em = severity_emoji.get(r["severity"], "⚪")
            txt += (
                f"{s_em} <b>#{r['id']}</b> │ {r['name'][:25]}\n"
                f"   📌 {r['vuln_type']} │ 👁️ {r['views']} │ 👤 @{r['username']}\n"
                f"   ➡️ /view_{r['id']}\n\n"
            )
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "favorites":
        favs = json.loads(get_user(uid, username)["favorites"] or "[]")
        if not favs:
            await q.edit_message_text("⭐ <b>المفضلة فارغة</b>\n\nأضف ثغرات للمفضلة عبر /fav_ID", parse_mode=ParseMode.HTML, reply_markup=back_kb())
            return
        rows = query(f"SELECT id,name FROM vulnerabilities WHERE id IN ({','.join(['?']*len(favs))})", tuple(favs))
        txt = f"⭐ <b>المفضلة</b>\n{DIVIDER}\n\n"
        for r in rows:
            txt += f"🔹 {r['name']} ➡️ /view_{r['id']}\n"
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "profile":
        u = get_user(uid, username)
        lvl = level_info(u["points"])
        bar = level_bar(u["points"])
        badges = json.loads(u["badges"] or "[]")
        titles = json.loads(u.get("titles") or "[]")
        days = 0
        if u["joined"]:
            days = (datetime.now() - datetime.fromisoformat(u["joined"])).days
        txt = (
            f"👤 <b>ملفك الشخصي</b>\n"
            f"{LINE}\n\n"
            f"╭─── 📋 <b>البيانات</b> ───╮\n"
            f"│ 🆔 المعرف: @{username}\n"
            f"│ 🎖️ اللقب: {get_title(uid)}\n"
            f"│ 📅 منذ: {days} يوم\n"
            f"│ 🔥 السلسلة: {u['streak']} يوم\n"
            f"╰──────────────────╯\n\n"
            f"╭─── 💎 <b>الأصول</b> ───╮\n"
            f"│ 💰 النقاط: <code>{u['points']}</code>\n"
            f"│ 🪙 T1: <code>{u['t1_coins']}</code>\n"
            f"│ {lvl['emoji']} المستوى: {lvl['name']}\n"
            f"│ 📈 {bar}\n"
            f"╰──────────────────╯\n\n"
            f"╭─── 🛡️ <b>الثغرات</b> ───╮\n"
            f"│ 📤 المرسلة: {u['total_vulns']}\n"
            f"│ ✅ المعتمدة: {u['approved_vulns']}\n"
            f"│ 👥 الدعوات: {u['total_invites']}\n"
            f"╰──────────────────╯\n\n"
            f"🏅 الشارات: {' '.join(badges) if badges else 'لا يوجد'}\n"
            f"🎖️ الألقاب: {' '.join([TITLES.get(t, '') + t for t in titles]) if titles else 'لا يوجد'}\n"
            f"{LINE}"
        )
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "leaders":
        rows = query("SELECT username,points FROM users ORDER BY points DESC LIMIT 15")
        medals = ["🥇", "🥈", "🥉"]
        txt = f"🏆 <b>لوحة المتصدرين</b>\n{LINE}\n\n"
        for i, r in enumerate(rows):
            medal = medals[i] if i < 3 else f"#{i+1}"
            bar_len = min(10, max(1, r["points"] // 50))
            bar = "█" * bar_len + "░" * (10 - bar_len)
            txt += f"{medal} @{r['username']}\n   💰 {r['points']} │ {bar}\n\n"
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "daily":
        u = get_user(uid, username)
        if u["last_daily"] and datetime.fromisoformat(u["last_daily"]).date() == datetime.now().date():
            next_day = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
            hours = int((next_day - datetime.now()).total_seconds() / 3600)
            mins = int(((next_day - datetime.now()).total_seconds() % 3600) / 60)
            txt = (
                f"⏰ <b>المكافأة اليومية</b>\n"
                f"{DIVIDER}\n\n"
                f"❌ استلمت مكافأتك اليوم بالفعل!\n\n"
                f"⏳ المتبقي: <code>{hours}س {mins}د</code>\n\n"
                f"🔥 سلسلتك الحالية: {u['streak']} يوم"
            )
            await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
            return
        streak = u["streak"]
        if u["last_daily"]:
            last = datetime.fromisoformat(u["last_daily"]).date()
            if (datetime.now().date() - last).days > 1:
                streak = 0
                execute("UPDATE users SET streak=0 WHERE user_id=?", (uid,))
        bonus = DAILY_REWARD + (streak * 2)
        execute("UPDATE users SET points=points+?, streak=streak+1, last_daily=? WHERE user_id=?", (bonus, datetime.now().isoformat(), uid))
        organic_level(uid)
        txt = (
            f"🎁 <b>المكافأة اليومية</b>\n"
            f"{LINE}\n\n"
            f"✅ تم الاستلام بنجاح!\n\n"
            f"💰 +{bonus} نقطة\n"
            f"🔥 السلسلة: {streak + 1} يوم\n"
            f"📈 مكافأة السلسلة: +{streak * 2} إضافي\n\n"
            f"💡 <i>عد غداً للحفاظ على سلسلتك!</i>"
        )
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "shop":
        rows = query("SELECT id,name,price,price_points,price_t1,currency,description FROM shop_products WHERE active=1 ORDER BY id DESC LIMIT 30")
        if not rows:
            await q.edit_message_text("🛒 <b>المتجر فارغ حالياً</b>\n\nترقبوا المنتجات الجديدة! 🔜", parse_mode=ParseMode.HTML, reply_markup=back_kb())
            return
        txt = f"🛒 <b>المتجر</b>\n{LINE}\n\n"
        for r in rows:
            price_display = ""
            if r["price_points"]:
                price_display += f"💰 {r['price_points']} نقاط  "
            if r["price_t1"]:
                price_display += f"🪙 {r['price_t1']} T1  "
            if not price_display and r["price"]:
                ce = "💰" if r["currency"] == "points" else "🪙"
                price_display = f"{ce} {r['price']} {r['currency']}"
            txt += (
                f"🔸 <b>{r['name']}</b>\n"
                f"   📝 {(r['description'] or '')[:40]}\n"
                f"   {price_display}\n"
                f"   ➡️ /buy_{r['id']}\n\n"
            )
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "buy_points":
        txt = (
            f"💰 <b>شراء نقاط</b>\n"
            f"{LINE}\n\n"
            f"💰 {SHOP_POINTS_PRICE} نقطة = 1 USD\n\n"
            f"📩 تواصل مع المالك للشراء:\n"
            f"👤 <a href='tg://user?id={OWNER_ID}'>اضغط هنا</a>"
        )
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "buy_t1":
        txt = (
            f"🪙 <b>شراء T1</b>\n"
            f"{LINE}\n\n"
            f"🪙 {SHOP_T1_PRICE} T1 = 1 USD\n\n"
            f"📩 تواصل مع المالك للشراء:\n"
            f"👤 <a href='tg://user?id={OWNER_ID}'>اضغط هنا</a>"
        )
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "my_titles":
        u = get_user(uid)
        titles = json.loads(u.get("titles") or "[]")
        current = u.get("current_title") or ""
        if not titles:
            await q.edit_message_text("🏅 ليس لديك ألقاب بعد.\n\nشارك ثغرات واحصل على نقاط!", parse_mode=ParseMode.HTML, reply_markup=back_kb())
            return
        txt = f"🏅 <b>ألقابك</b>\n{LINE}\n\n"
        for t in titles:
            marker = "✅" if t == current else "⬜"
            emoji = TITLES.get(t, "🏅")
            txt += f"{marker} {emoji} {t}\n"
        txt += f"\n{DIVIDER}\nلتغيير اللقب أرسل: /settitle_الرقم"
        buttons = []
        for i, t in enumerate(titles[:10], 1):
            buttons.append([InlineKeyboardButton(f"{TITLES.get(t, '🏅')} {t}", callback_data=f"settitle_{t}")])
        buttons.append([InlineKeyboardButton("🏠 الرئيسية", callback_data="home")])
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(buttons))
        return
    if q.data.startswith("settitle_"):
        title = q.data.split("_", 1)[1]
        set_current_title(uid, title)
        await q.answer(f"✅ تم تعيين اللقب: {title}")
        u = get_user(uid)
        lvl = level_info(u["points"])
        txt = (
            f"🏠 <b>القائمة الرئيسية</b>\n"
            f"{DIVIDER}\n"
            f"💰 النقاط: <code>{u['points']}</code> │ 🪙 T1: <code>{u['t1_coins']}</code>\n"
            f"{lvl['emoji']} المستوى: {lvl['name']}\n"
            f"{DIVIDER}"
        )
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=home_kb(uid))
        return
    if q.data == "notifs":
        rows = query("SELECT message,created_at FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 20", (uid,))
        execute("UPDATE notifications SET read=1 WHERE user_id=?", (uid,))
        if not rows:
            await q.edit_message_text("🔔 <b>لا توجد إشعارات</b>", parse_mode=ParseMode.HTML, reply_markup=back_kb())
            return
        txt = f"🔔 <b>الإشعارات</b>\n{LINE}\n\n"
        for r in rows:
            date = r["created_at"][:16].replace("T", " ⏰ ")
            txt += f"📌 {r['message']}\n   🕐 {date}\n\n"
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "ai_help":
        context.user_data["mode"] = "ai_help"
        u = get_user(uid, username)
        txt = (
            f"🤖 <b>مساعد الذكاء الاصطناعي</b>\n"
            f"{LINE}\n\n"
            f"💬 <b>تكلفة كل رسالة: {AI_CHAT_COST} نقطة</b>\n"
            f"💰 رصيدك الحالي: <code>{u['points']}</code> نقطة\n\n"
            "📝 يمكنك السؤال عن أي شي:\n"
            "🔹 اكتشاف الثغرات الأمنية\n"
            "🔹 أنواع الثغرات وشرحها\n"
            "🔹 طرق الحماية والتأمين\n"
            "🔹 تحليل الأكواد\n"
            "🔹 Bug Bounty\n"
            "🔹 مواضيع عامة\n\n"
            "📝 <i>أرسل سؤالك الآن...</i>\n\n"
            "🗑️ لمسح المحادثة: /clear_ai"
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🗑️ مسح المحادثة", callback_data="clear_ai")],
            [InlineKeyboardButton("🏠 الرئيسية", callback_data="home")],
        ])
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=kb)
        return
    if q.data == "clear_ai":
        clear_ai_history(uid)
        context.user_data["mode"] = "ai_help"
        await q.edit_message_text(
            "🗑️ <b>تم مسح المحادثة</b>\n\nأرسل سؤالك الجديد 💬",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🏠 الرئيسية", callback_data="home")],
            ]),
        )
        return
    if q.data == "ai_scan":
        context.user_data["mode"] = "ai_scan"
        u = get_user(uid, username)
        txt = (
            f"🔍 <b>فحص أمني شامل للمواقع</b>\n"
            f"{LINE}\n\n"
            f"💰 التكلفة: <b>{AI_SCAN_COST} نقطة</b>\n"
            f"💳 رصيدك: <code>{u['points']}</code> نقطة\n\n"
            "📋 <b>الفحص يشمل:</b>\n"
            "🔒 تحليل شهادة SSL/TLS\n"
            "🛡️ فحص هيدرات الأمان\n"
            "🚪 اكتشاف لوحات الإدارة\n"
            "📁 اكتشاف الملفات الحساسة\n"
            "🛠️ اكتشاف التقنيات المستخدمة\n"
            "🛡️ اكتشاف جدران الحماية\n"
            "🔍 تحليل HTML\n"
            "📊 تقرير مفصل بالثغرات\n\n"
            "🌐 <b>أرسل رابط الموقع الآن:</b>\n"
            "<i>مثال: https://example.com</i>"
        )
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "suggest":
        context.user_data["mode"] = "suggest"
        txt = (
            f"💡 <b>اقتراح تطوير</b>\n"
            f"{DIVIDER}\n\n"
            "📝 أرسل اقتراحك الآن:\n\n"
            "💭 يمكنك اقتراح:\n"
            "• ميزات جديدة\n"
            "• تحسينات على البوت\n"
            "• الإبلاغ عن مشكلة\n"
            "• أي فكرة إبداعية!"
        )
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "referral":
        bot_info = await context.bot.get_me()
        ref_link = f"https://t.me/{bot_info.username}?start=ref_{uid}"
        u = get_user(uid)
        txt = (
            f"🔗 <b>رابط الدعوة الخاص بك</b>\n"
            f"{LINE}\n\n"
            f"<code>{ref_link}</code>\n\n"
            f"📊 <b>إحصائياتك:</b>\n"
            f"👥 الدعوات: {u['total_invites']}\n"
            f"💰 النقاط من الدعوات: {u['total_invites'] * 10}\n\n"
            f"🎁 كل دعوة = 10 نقاط!\n"
            f"🏆 كل 5 دعوات = مكافأة خاصة!"
        )
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=back_kb())
        return
    if q.data == "admin" and is_owner(uid):
        pending = len(query("SELECT id FROM vulnerabilities WHERE status='pending'"))
        suggs = len(query("SELECT id FROM suggestions WHERE status='pending'"))
        total_users = len(query("SELECT user_id FROM users"))
        txt = (
            f"⚙️ <b>لوحة التحكم</b>\n"
            f"{LINE}\n\n"
            f"📊 <b>الإحصائيات:</b>\n"
            f"👥 المستخدمين: {total_users}\n"
            f"⏳ ثغرات معلقة: {pending}\n"
            f"💡 اقتراحات معلقة: {suggs}\n"
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("📝 مراجعة الثغرات", callback_data="admin_vulns")],
            [InlineKeyboardButton("💡 مراجعة الاقتراحات", callback_data="admin_suggs")],
            [InlineKeyboardButton("👥 إدارة المستخدمين", callback_data="admin_users")],
            [InlineKeyboardButton("💰 إضافة نقاط", callback_data="admin_add_points")],
            [InlineKeyboardButton("🪙 إضافة T1", callback_data="admin_add_t1")],
            [InlineKeyboardButton("📢 إرسال إعلان", callback_data="admin_broadcast")],
            [InlineKeyboardButton("🏠 الرئيسية", callback_data="home")],
        ])
        await q.edit_message_text(txt, parse_mode=ParseMode.HTML, reply_markup=kb)
        return

async def message_handler(update, context):
    uid = update.effective_user.id
    username = update.effective_user.username or update.effective_user.first_name or "مستخدم"
    text = update.message.text
    if is_banned(uid):
        return
    if not await ensure_subscribed(update, context, uid):
        return
    if context.user_data.get("mode") == "ai_help":
        u = get_user(uid)
        if u["points"] < AI_CHAT_COST:
            await update.message.reply_text(f"❌ <b>رصيد غير كافي</b>\n\nتحتاج {AI_CHAT_COST} نقطة", parse_mode=ParseMode.HTML)
            return
        msg = await update.message.reply_text("🤔 جاري التفكير...")
        response = ai_call(text, mode="help", user_id=uid)
        if response:
            execute("UPDATE users SET points=points-? WHERE user_id=?", (AI_CHAT_COST, uid))
            await msg.edit_text(f"🤖 <b>مساعد AI:</b>\n\n{response}\n\n<i>تم خصم {AI_CHAT_COST} نقطة</i>", parse_mode=ParseMode.HTML)
        else:
            await msg.edit_text("❌ عذراً، حدث خطأ. حاول مرة أخرى.")
        return
    if context.user_data.get("mode") == "ai_scan":
        u = get_user(uid)
        if u["points"] < AI_SCAN_COST:
            await update.message.reply_text(f"❌ <b>رصيد غير كافي</b>\n\nتحتاج {AI_SCAN_COST} نقطة", parse_mode=ParseMode.HTML)
            return
        url = text.strip()
        msg = await update.message.reply_text("🔍 جاري الفحص الأمني الشامل...\n⏳ قد يستغرق دقيقة...")
        try:
            report = full_scan(url)
            execute("UPDATE users SET points=points-? WHERE user_id=?", (AI_SCAN_COST, uid))
            part1 = format_scan_report(report)
            part2 = format_scan_report_part2(report)
            await msg.edit_text(f"{part1}\n\n<i>تم خصم {AI_SCAN_COST} نقطة</i>", parse_mode=ParseMode.HTML)
            if part2:
                await update.message.reply_text(part2, parse_mode=ParseMode.HTML)
            if DEEPSEEK_API_KEY:
                ai_msg = await update.message.reply_text("🤖 جاري تحليل الثغرات بالذكاء الاصطناعي...")
                ai_prompt = build_ai_prompt(report)
                ai_response = ai_call(ai_prompt, mode="scan")
                if ai_response:
                    await ai_msg.edit_text(f"🤖 <b>تحليل AI المتقدم:</b>\n\n{ai_response}", parse_mode=ParseMode.HTML)
                else:
                    await ai_msg.delete()
        except Exception as e:
            await msg.edit_text(f"❌ حدث خطأ في الفحص:\n{str(e)[:100]}")
        context.user_data.pop("mode", None)
        return
    if context.user_data.get("mode") == "suggest":
        execute("INSERT INTO suggestions (user_id, username, suggestion, status, created_at) VALUES (?, ?, ?, 'pending', ?)", (uid, username, text, datetime.now().isoformat()))
        await update.message.reply_text("✅ <b>تم إرسال اقتراحك</b>\n\nشكراً لمساهمتك في تطوير البوت! 🎉", parse_mode=ParseMode.HTML, reply_markup=back_kb())
        context.user_data.pop("mode", None)
        return
    if context.user_data.get("adding"):
        step = context.user_data.get("v_step", 0)
        data = context.user_data.get("v_data", {})
        if step == 0:
            data["name"] = text
            context.user_data["v_step"] = 1
            await update.message.reply_text(
                f"✅ <b>الاسم:</b> {text}\n\n"
                "📝 الآن أرسل <b>نوع الثغرة</b>:\n\n"
                "<i>مثال: XSS, SQLi, CSRF, RCE</i>",
                parse_mode=ParseMode.HTML
            )
        elif step == 1:
            data["vuln_type"] = text
            context.user_data["v_step"] = 2
            await update.message.reply_text(
                f"✅ <b>النوع:</b> {text}\n\n"
                "📝 أرسل <b>النظام المستهدف</b>:\n\n"
                "<i>مثال: Windows, Linux, Web Application</i>",
                parse_mode=ParseMode.HTML
            )
        elif step == 2:
            data["target_system"] = text
            context.user_data["v_step"] = 3
            await update.message.reply_text(
                f"✅ <b>النظام:</b> {text}\n\n"
                "📝 أرسل <b>الوصف المفصل</b>:\n\n"
                "<i>اشرح الثغرة بالتفصيل</i>",
                parse_mode=ParseMode.HTML
            )
        elif step == 3:
            data["description"] = text
            context.user_data["v_step"] = 4
            await update.message.reply_text(
                f"✅ <b>الوصف مسجل</b>\n\n"
                "📝 أرسل <b>إثبات الثغرة (PoC)</b>:\n\n"
                "<i>خطوات الاستغلال أو الكود</i>",
                parse_mode=ParseMode.HTML
            )
        elif step == 4:
            data["proof"] = text
            execute(
                "INSERT INTO vulnerabilities (name, vuln_type, target_system, description, proof, user_id, username, status, created_at, severity) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, 'medium')",
                (data["name"], data["vuln_type"], data["target_system"], data["description"], data["proof"], uid, username, datetime.now().isoformat())
            )
            execute("UPDATE users SET total_vulns=total_vulns+1 WHERE user_id=?", (uid,))
            add_notification(uid, "📝 تم إرسال ثغرتك للمراجعة")
            await update.message.reply_text(
                "✅ <b>تم إرسال الثغرة بنجاح!</b>\n\n"
                "⏳ سيتم مراجعتها قريباً\n"
                "🔔 ستصلك إشعار عند الموافقة",
                parse_mode=ParseMode.HTML,
                reply_markup=back_kb()
            )
            context.user_data.clear()

async def error_handler(update, context):
    print(f"Error: {context.error}")

def main():
    init_db()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, message_handler))
    app.add_handler(ChatMemberHandler(chat_member_handler, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_error_handler(error_handler)
    print("🤖 البوت يعمل الآن...")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
