import json
import logging
import os
import random
import requests
import time
from io import BytesIO
from datetime import datetime, date
from telegram import (
    Update, 
    InlineKeyboardButton, 
    InlineKeyboardMarkup, 
    ReplyKeyboardMarkup, 
    KeyboardButton
)
from telegram.ext import (
    ApplicationBuilder, 
    CommandHandler, 
    MessageHandler, 
    CallbackQueryHandler, 
    ContextTypes, 
    filters
)

# ═══════════════════════════════════════════════════════════════════════════
# ⚙️ CONFIGURATION & LOGGING
# ═══════════════════════════════════════════════════════════════════════════

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# 🔐 API Credentials
BOT_TOKEN = "8852290846:AAFOAj3b0JtmxM3Y_-xZ7qJu3IPWC3lANpQ"
GEMINI_API_KEY = "AQ.Ab8RN6I1lc5omBOOoAW37zeQJnJFOCuqWS2jqjVLO9m3GPaDtQ"

# 👑 Admin Telegram Chat ID
ADMIN_ID = 6252147135 

# File Paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
USERS_DB_PATH = os.path.join(BASE_DIR, 'users.json')
QUESTIONS_DB_PATH = os.path.join(BASE_DIR, 'questions.json')
SCORES_DB_PATH = os.path.join(BASE_DIR, 'scores.json')

# In-Memory Active Sessions
user_sessions = {}
daily_challenge_tracker = {}  # Tracks daily challenge attempts by date

# ═══════════════════════════════════════════════════════════════════════════
# 📁 DATABASE & STORAGE HANDLERS
# ═══════════════════════════════════════════════════════════════════════════

def load_json(file_path):
    if os.path.exists(file_path):
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error reading {file_path}: {e}")
            return {}
    return {}

def save_json(file_path, data):
    try:
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
    except Exception as e:
        logger.error(f"Error writing to {file_path}: {e}")

def load_users():
    return load_json(USERS_DB_PATH)

def save_user(chat_id, user_data):
    users = load_users()
    users[str(chat_id)] = user_data
    save_json(USERS_DB_PATH, users)

def load_questions():
    return load_json(QUESTIONS_DB_PATH)

def load_scores():
    return load_json(SCORES_DB_PATH)

def update_user_score(chat_id, points):
    scores = load_scores()
    str_id = str(chat_id)
    current_score = scores.get(str_id, 0)
    scores[str_id] = current_score + points
    save_json(SCORES_DB_PATH, scores)

# ═══════════════════════════════════════════════════════════════════════════
# 🤖 GEMINI 3.6 FLASH INTEGRATION (TEXT & VISION)
# ═══════════════════════════════════════════════════════════════════════════

def ask_gemini_36_flash(prompt: str, image_bytes: bytes = None) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.6-flash:generateContent?key={GEMINI_API_KEY}"
    headers = {"Content-Type": "application/json"}
    
    parts = []
    if image_bytes:
        import base64
        encoded_image = base64.b64encode(image_bytes).decode('utf-8')
        parts.append({
            "inline_data": {
                "mime_type": "image/jpeg",
                "data": encoded_image
            }
        })
    
    parts.append({"text": prompt})
    
    payload = {
        "contents": [{"parts": parts}],
        "system_instruction": {
            "parts": [{
                "text": "You are Vibe AI, an expert, high-speed Ethiopian High School Entrance Exam (UEE) tutor. "
                        "Provide sharp, well-structured, clear explanations using bullet points where necessary."
            }]
        },
        "generationConfig": {
            "maxOutputTokens": 600,
            "temperature": 0.3
        }
    }
    
    for attempt in range(3):
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=45)
            if response.status_code == 200:
                data = response.json()
                return data["candidates"][0]["content"]["parts"][0]["text"]
            elif response.status_code == 429:
                time.sleep(3 * (attempt + 1))
            else:
                break
        except Exception as e:
            logger.error(f"Request exception: {e}")
            time.sleep(2)

    return "⚠️ AI አገልግሎቱ በአሁኑ ሰዓት ተጨናንቋል። እባክህ ከጥቂት ሰከንዶች በኋላ ደግመህ ይሞክሩ!"

# ═══════════════════════════════════════════════════════════════════════════
# ⌨️ UI & KEYBOARD BUILDERS
# ═══════════════════════════════════════════════════════════════════════════

def get_main_keyboard():
    keyboard = [
        ["📚 Short Notes", "❓ Practice Questions"],
        ["💡 Ask AI Study Assistant", "🏆 Leaderboard"],
        ["🔥 Daily Challenge", "📊 My Stats"]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_contact_keyboard():
    keyboard = [[KeyboardButton("📱 Share Phone Number", request_contact=True)]]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, one_time_keyboard=True)

def get_subject_keyboard(action_type):
    subjects = ["Physics", "Chemistry", "Biology", "Math", "English", "Civics", "SAT"]
    keyboard = []
    for i in range(0, len(subjects), 2):
        row = [InlineKeyboardButton(f"{subjects[i]} 📖", callback_data=f"{action_type}_{subjects[i]}")]
        if i + 1 < len(subjects):
            row.append(InlineKeyboardButton(f"{subjects[i+1]} 📖", callback_data=f"{action_type}_{subjects[i+1]}"))
        keyboard.append(row)
    keyboard.append([InlineKeyboardButton("↩️ Back to Main Menu", callback_data="back_main")])
    return InlineKeyboardMarkup(keyboard)

# ═══════════════════════════════════════════════════════════════════════════
# 💬 REGISTRATION & CORE HANDLERS
# ═══════════════════════════════════════════════════════════════════════════

async def safe_reply(update: Update, text: str, reply_markup=None):
    try:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=reply_markup)
    except Exception:
        await update.message.reply_text(text, reply_markup=reply_markup)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = str(update.effective_chat.id)
    users = load_users()
    context.user_data['asking_ai'] = False

    if chat_id in users:
        user_info = users[chat_id]
        welcome_msg = (
            f"🌟 *እንኳን ደህና መጣህ {user_info.get('full_name')}!*\n\n"
            f"🎓 *Vibe Study Bot 2026 Edition*\n"
            f"የምትፈልገውን የትምህርት አገልግሎት ከታች ካለው ሜኑ ምረጥ፦"
        )
        await safe_reply(update, welcome_msg, reply_markup=get_main_keyboard())
        return

    context.user_data['reg_state'] = 'WAITING_PHONE'
    reg_msg = (
        "👋 *ሰላም! ወደ Vibe Study Bot 2026 እንኳን ደህና መጣህ!*\n\n"
        "ይህ ቦት የዩኒቨርሲቲ መግቢያ ፈተና (UEE) ዝግጅትህን ለማቀላጠፍ የተዘጋጀ ነው።\n"
        "ለመጀመር እባክህ ከታች ያለውን *'Share Phone Number'* ቁልፍ በመጫን ስልክ ቁጥርህን አጋራ።"
    )
    await safe_reply(update, reg_msg, reply_markup=get_contact_keyboard())

async def handle_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get('reg_state') == 'WAITING_PHONE':
        contact = update.message.contact
        context.user_data['phone'] = contact.phone_number
        context.user_data['reg_state'] = 'WAITING_NAME'
        await safe_reply(update, "✅ *ስልክ ቁጥርህ በስኬት ተመዝግቧል!*\n\nአሁን ደግሞ እባክህ *ሙሉ ስምህን (የአባትህንም ጨምረህ)* ጻፍልኝ፦")

async def handle_registration_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = str(update.effective_chat.id)
    full_name = update.message.text.strip()

    if len(full_name.split()) < 2:
        await safe_reply(update, "⚠️ እባክህ *ስም እና የአባት ስም* አሟልተህ አስገባ፦")
        return

    user_data = {
        "full_name": full_name,
        "phone": context.user_data.get('phone'),
        "telegram_username": update.effective_user.username or "N/A",
        "registered_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }

    save_user(chat_id, user_data)
    context.user_data['reg_state'] = None

    await safe_reply(
        update,
        f"🎉 *ምዝገባህ በስኬት ተጠናቋል!*\n\nመልካም የጥናት ጊዜ ይሁንልህ፣ *{full_name}*! 📚",
        reply_markup=get_main_keyboard()
    )

# ═══════════════════════════════════════════════════════════════════════════
# 📊 NAVIGATION & DASHBOARD FEATURES
# ═══════════════════════════════════════════════════════════════════════════

async def handle_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    chat_id = str(update.effective_chat.id)
    context.user_data['asking_ai'] = False

    if text == "📚 Short Notes":
        await safe_reply(update, "📖 *ምረጥ፡ ለየትኛው የትምህርት ዓይነት ኖት ትፈልጋለህ?*", reply_markup=get_subject_keyboard("notes"))

    elif text == "❓ Practice Questions":
        await safe_reply(update, "🎯 *ምረጥ፡ የትኛውን የትምህርት ዓይነት መፈተን ትፈልጋለህ?*", reply_markup=get_subject_keyboard("quiz"))

    elif text == "💡 Ask AI Study Assistant":
        await safe_reply(update, "🤖 *Gemini 3.6 AI Study Assistant*\n\n"
                                 "💬 ማንኛውንም ጥያቄ በጽሁፍ መጻፍ ወይም የጥያቄውን **ፎቶ አንስተህ** መላክ ትችላለህ!\n"
                                 "(ለመውጣት `/cancel` ብለህ ጻፍ)")
        context.user_data['asking_ai'] = True

    elif text == "🏆 Leaderboard":
        scores = load_scores()
        users = load_users()
        sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:10]
        
        lb_text = "🏆 *Top 10 High Scorers Leaderboard*\n\n"
        if not sorted_scores:
            lb_text += "እስካሁን ምንም ነጥብ አልተመዘገበም። የመጀመሪያው ተወዳዳሪ ሁን!"
        else:
            medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
            for idx, (uid, sc) in enumerate(sorted_scores):
                uname = users.get(uid, {}).get("full_name", "Anonymous Student")
                lb_text += f"{medals[idx]} *{uname}* — {sc} Points\n"
                
        await safe_reply(update, lb_text, reply_markup=get_main_keyboard())

    elif text == "🔥 Daily Challenge":
        today_str = date.today().isoformat()
        
        # Check if user already played today's challenge
        if chat_id in daily_challenge_tracker and daily_challenge_tracker[chat_id] == today_str:
            await safe_reply(update, "⛔ *የዛሬውን Daily Challenge ጨርሰሃል!*\n\nለዛሬ የተዘጋጀው 1 ጥያቄ ብቻ ነው። እባክህ ለነገ ጠብቅ! 🌟", reply_markup=get_main_keyboard())
            return

        all_q = load_questions()
        if not all_q:
            await safe_reply(update, "⚠️ የዛሬው Daily Challenge አልተጫነም። በኋላ ደግመህ ይሞክሩ!")
            return
            
        subj = random.choice(list(all_q.keys()))
        q_list = all_q[subj]
        if q_list:
            daily_q = random.choice(q_list)
            q_text = f"🔥 *DAILY CHALLENGE ({subj}) - 1 ጥያቄ ብቻ*\n\n*{daily_q['q']}*\n\n"
            for k, v in daily_q['options'].items():
                q_text += f"{k}) {v}\n"
            
            keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton(opt, callback_data=f"dailyans_{opt}_{daily_q['ans']}")] for opt in ["A", "B", "C", "D"]
            ])
            await safe_reply(update, q_text, reply_markup=keyboard)

    elif text == "📊 My Stats":
        scores = load_scores()
        user_score = scores.get(chat_id, 0)
        session = user_sessions.get(int(chat_id), {})
        
        stats_msg = (
            f"📊 *የአንተ የጥናት ስታቲስቲክስ*\n\n"
            f"👤 *ተማሪ:* {load_users().get(chat_id, {}).get('full_name', 'Student')}\n"
            f"⭐ *የተሰበሰበ ጠቅላላ ነጥብ:* {user_score} Points\n"
            f"📚 *የመጨረሻ Quiz Subject:* {session.get('subject', 'N/A')}\n"
            f"🎯 *የመጨረሻ ዙር ውጤት:* {session.get('score', 0)}/10"
        )
        await safe_reply(update, stats_msg, reply_markup=get_main_keyboard())

# ═══════════════════════════════════════════════════════════════════════════
# 🎯 QUIZ ENGINE (BATCH RANDOM SAMPLING)
# ═══════════════════════════════════════════════════════════════════════════

def start_new_10_questions_round(chat_id: int):
    session = user_sessions[chat_id]
    all_questions = load_questions().get(session["subject"], [])
    
    unasked_questions = [q for q in all_questions if q['q'] not in session["used_questions"]]
    if not unasked_questions:
        session["used_questions"] = set()
        unasked_questions = all_questions

    num_to_select = min(10, len(unasked_questions))
    session["current_batch"] = random.sample(unasked_questions, num_to_select) if unasked_questions else []
    session["current_q_idx"] = 0
    session["score"] = 0

async def send_question(update: Update, context: ContextTypes.DEFAULT_TYPE, chat_id: int):
    session = user_sessions.get(chat_id)
    if not session:
        return

    batch = session.get("current_batch", [])
    q_idx = session.get("current_q_idx", 0)

    if q_idx >= len(batch):
        score = session['score']
        total = len(batch)
        update_user_score(chat_id, score * 10)
        
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Yes, 10 More Questions!", callback_data="continue_more")],
            [InlineKeyboardButton("🛑 Stop & Exit", callback_data="back_main")]
        ])
        msg = (
            f"🎯 *10 Questions Round Completed!*\n\n"
            f"📊 Score: *{score}/{total}*\n"
            f"⭐ Earned: *{score * 10} Leaderboard Points*\n\n"
            f"Do you want to continue with 10 more questions?"
        )
        await context.bot.send_message(chat_id, msg, parse_mode="Markdown", reply_markup=keyboard)
        return

    item = batch[q_idx]
    session["used_questions"].add(item['q'])
    
    q_text = f"*Question {q_idx + 1} of {len(batch)}*\n\n*{item['q']}*\n\n"
    for k, v in item['options'].items():
        q_text += f"{k}) {v}\n"

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(opt, callback_data=f"ans_{q_idx}_{opt}_{item['ans']}") for opt in ["A", "B", "C", "D"]]
    ])
    await context.bot.send_message(chat_id, q_text, parse_mode="Markdown", reply_markup=keyboard)

# ═══════════════════════════════════════════════════════════════════════════
# 🔘 CALLBACK QUERY HANDLER (BUTTON DISABLE FEATURE INCLUDED)
# ═══════════════════════════════════════════════════════════════════════════

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = str(query.message.chat.id)
    data = query.data

    try:
        if data.startswith("quiz_"):
            subject = data.split("_", 1)[1]
            subject = data.split("_", 1)[1]
            questions = load_questions().get(subject, [])
            if not questions:
                await query.message.reply_text(f"❌ No questions available for {subject} yet!", parse_mode="Markdown")
                return

            user_sessions[int(chat_id)] = {
                "subject": subject,
                "used_questions": set(),
                "current_batch": [],
                "current_q_idx": 0,
                "score": 0
            }
            start_new_10_questions_round(int(chat_id))
            await query.message.reply_text(f"🎯 *Starting {subject} Quiz!*\n\nPreparing 10 questions...", parse_mode="Markdown")
            await send_question(update, context, int(chat_id))

        elif data.startswith("notes_"):
            subject = data.split("_", 1)[1]
            
            # 📁 የሁሉም ትምህርቶች PDF File IDs
            PDF_NOTES = {
                "Chemistry": "BQACAgQAAxkBAAFSg8xqiv6CkuqcvKLI-WBQa0e3IPJMsgACxigaAm0QWFDzxFQq32A9DTOE",
                "Physics": "YOUR_PHYSICS_FILE_ID_HERE",
                "Biology": "YOUR_BIOLOGY_FILE_ID_HERE",
                "Math": "BQACAgQAAxkBAAFShglqix0rsMQDMqkkES8Do9stpNnVXAACBSEAAr_QUFNGzWrSnajGuD0E",
                "English": "BQACAgQAAxkBAAFShgdqix0rGW8bc5UF8jXImctDZzmgtwACAyEAAr_QUFOg0ltMFm9dgj0E",
                "Civics": "YOUR_CIVICS_FILE_ID_HERE",
                "SAT": "BQACAgQAAxkBAAFShghqix0rKhjKYeiTh0cuEqhx6yDrDgACBCEAAr_QUFPHunURWlKqAT0E"
            }      
            # ፋይሉ ከተመዘገበ PDF ይልካል፡ ካልተመዘገበ በ AI generate ያደርጋል
            if subject in PDF_NOTES and not PDF_NOTES[subject].startswith("YOUR_"):
                await context.bot.send_document(
                    chat_id=int(chat_id),
                    document=PDF_NOTES[subject],
                    caption=f"📚 *{subject} Short Notes (2026 UEE Edition PDF)*",
                    parse_mode="Markdown"
                )
            else:
                loading_msg = await query.message.reply_text(f"⏳ *Generating Summary Notes for {subject}...*")
                prompt = f"Create a comprehensive 1-page Ethiopian Grade 12 UEE High-Yield Short Note for {subject}. Include main formulas, definitions, and laws."
                ai_notes = ask_gemini_36_flash(prompt)
                
                bio = BytesIO(ai_notes.encode('utf-8'))
                bio.name = f"{subject}_Short_Notes_2026.txt"
                
                await context.bot.send_document(
                    chat_id=int(chat_id),
                    document=bio,
                    caption=f"📁 *{subject} Short Notes (2026 UEE Edition)*",
                    parse_mode="Markdown"
                )
                await loading_msg.delete()

        elif data.startswith("ans_"):
            # Disable buttons after click
            try:
                await query.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass

            parts = data.split("_")
            q_idx, chosen_opt, correct_ans = int(parts[1]), parts[2], parts[3]
            if int(chat_id) not in user_sessions:
                await query.answer("❌ Session expired", show_alert=True)
                return

            batch = user_sessions[int(chat_id)]["current_batch"]
            exp = batch[q_idx].get("exp", "No detailed explanation provided.")

            if chosen_opt == correct_ans:
                user_sessions[int(chat_id)]["score"] += 1
                result = f"🟢 *Correct!* 🎉"
            else:
                result = f"🔴 *Incorrect*\n\n❌ Choice: *{chosen_opt}*\n✅ Correct: *{correct_ans}*\n\n💡 *Explanation:*\n{exp}"

            next_kb = InlineKeyboardMarkup([[InlineKeyboardButton("➡️ Next Question", callback_data="next_q")]])
            await query.message.reply_text(result, parse_mode="Markdown", reply_markup=next_kb)

        elif data.startswith("dailyans_"):
            today_str = date.today().isoformat()

            # Prevent double click / already completed logic
            if chat_id in daily_challenge_tracker and daily_challenge_tracker[chat_id] == today_str:
                await query.answer("⛔ የዛሬውን Daily Challenge አጠናቅቀሃል!", show_alert=True)
                return

            # Lock user attempt for today
            daily_challenge_tracker[chat_id] = today_str

            # REMOVE/DISABLE THE BUTTONS FROM ORIGINAL MESSAGE IMMEDIATELY
            try:
                await query.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass

            parts = data.split("_")
            chosen, correct = parts[1], parts[2]
            
            if chosen == correct:
                update_user_score(int(chat_id), 50)
                await query.message.reply_text("🎉 *በትክክል ተመልሷል!* +50 Leaderboard Points አግኝተሃል! 🔥\n\n⛔ የዛሬው Daily Challenge ተጠናቋል። ነገ አዲስ ጥያቄ ይዞ ይመጣል።", parse_mode="Markdown")
            else:
                await query.message.reply_text(f"❌ *ተሳስቷል!* ትክክለኛው መልስ *{correct}* ነበር።\n\n⛔ የዛሬው ዕድል አልቋል፣ ለዛሬ ሌላ ሙከራ የለም። ነገ እንደገና ሞክር!", parse_mode="Markdown")

        elif data == "next_q":
            if int(chat_id) in user_sessions:
                user_sessions[int(chat_id)]["current_q_idx"] += 1
                await send_question(update, context, int(chat_id))

        elif data == "continue_more":
            if int(chat_id) in user_sessions:
                start_new_10_questions_round(int(chat_id))
                await query.message.reply_text("🔄 *Loading 10 new questions...*", parse_mode="Markdown")
                await send_question(update, context, int(chat_id))

        elif data == "back_main":
            if int(chat_id) in user_sessions:
                del user_sessions[int(chat_id)]
            await query.message.reply_text("🏠 Back to Main Menu", reply_markup=get_main_keyboard())

    except Exception as e:
        logger.error(f"Callback error: {e}")

# ═══════════════════════════════════════════════════════════════════════════
# 📸 MULTIMEDIA & AI TEXT ROUTER
# ═══════════════════════════════════════════════════════════════════════════

async def handle_photo_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = str(update.effective_chat.id)
    users = load_users()

    if chat_id not in users:
        await safe_reply(update, "⚠️ *እባክህ በመጀመሪያ ተመዝገብ!*", reply_markup=get_contact_keyboard())
        return

    if context.user_data.get('asking_ai', False):
        await context.bot.send_chat_action(update.effective_chat.id, "typing")
        photo_file = await update.message.photo[-1].get_file()
        image_bytes = await photo_file.download_as_bytearray()

        caption = update.message.caption or "Solve and explain this study problem step by step."
        reply_text = ask_gemini_36_flash(caption, image_bytes=bytes(image_bytes))
        await safe_reply(update, f"🤖 *AI Vision Analysis*\n\n{reply_text}", reply_markup=get_main_keyboard())

async def handle_all_text_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = str(update.effective_chat.id)
    users = load_users()

    if context.user_data.get('reg_state') == 'WAITING_NAME':
        await handle_registration_name(update, context)
        return

    if chat_id not in users:
        context.user_data['reg_state'] = 'WAITING_PHONE'
        await safe_reply(update, "⚠️ *እባክህ በመጀመሪያ ተመዝገብ!*\n\nከታች ያለውን ቁልፍ ተጭነህ የስልክ ቁጥርህን አጋራ።", reply_markup=get_contact_keyboard())
        return

    if context.user_data.get('asking_ai', False):
        if update.message.text == "/cancel":
            context.user_data['asking_ai'] = False
            await safe_reply(update, "Back to Main Menu! 🏠", reply_markup=get_main_keyboard())
            return

        await context.bot.send_chat_action(update.effective_chat.id, "typing")
        prompt = update.message.text
        reply_text = ask_gemini_36_flash(prompt)
        await safe_reply(update, f"🤖 *AI Assistant (Gemini 3.6)*\n\n{reply_text}", reply_markup=get_main_keyboard())

# ═══════════════════════════════════════════════════════════════════════════
# 👑 ADMIN COMMAND HANDLERS
# ═══════════════════════════════════════════════════════════════════════════

async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if chat_id != ADMIN_ID:
        await safe_reply(update, "⛔ ይህ ትእዛዝ ለአስተዳዳሪዎች ብቻ የተፈቀደ ነው!")
        return

    users = load_users()
    total_users = len(users)
    
    admin_msg = (
        f"👑 *Admin Dashboard 2026*\n\n"
        f"👥 Total Registered Users: *{total_users}*\n\n"
        f"ለማውረድ /export_users የሚለውን ይጫኑ።"
    )
    await safe_reply(update, admin_msg)

async def export_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    if chat_id != ADMIN_ID:
        return

    users_data = load_users()
    bio = BytesIO(json.dumps(users_data, indent=4, ensure_ascii=False).encode('utf-8'))
    bio.name = f"registered_users_{datetime.now().strftime('%Y%m%d')}.json"

    await context.bot.send_document(
        chat_id=chat_id,
        document=bio,
        caption="📁 *Registered Users Database Export*"
    )

# ═══════════════════════════════════════════════════════════════════════════
# 🚀 BOT INITIALIZATION ENGINE
# ═══════════════════════════════════════════════════════════════════════════

def main():
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(CommandHandler("export_users", export_users))
    
    app.add_handler(MessageHandler(
        filters.Regex("^(📚 Short Notes|❓ Practice Questions|💡 Ask AI Study Assistant|🏆 Leaderboard|🔥 Daily Challenge|📊 My Stats)$"),
        handle_menu
    ))
    
    app.add_handler(MessageHandler(filters.CONTACT, handle_contact))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo_message))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_all_text_messages))

    logger.info("🤖 Vibe Study Bot 2026 is fully operational!")
    print("✨ Bot is live with Gemini 3.6 Flash! Press Ctrl+C to terminate.")
    app.run_polling(allowed_updates=["message", "callback_query"])

if __name__ == '__main__':
    main()
