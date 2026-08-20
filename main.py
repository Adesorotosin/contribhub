import datetime
import json

import secrets
from pathlib import Path

from telegram import (
    Update,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    KeyboardButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup
)

from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters
)

from config import BOT_TOKEN

from database import (
    get_connection,
    initialize_database,
    migrate_database,

    get_member_by_telegram_id,
    create_member,

    create_organization,
    get_organization_by_invite_code,
    get_organization_by_id,

    add_member_to_organization,
    get_member_organizations,
    get_organization_members,
    get_member_by_id,

    create_contribution_scheme,
    get_contribution_schemes,

    create_obligations_for_scheme,
    create_obligations_for_scheme_for_member,
    get_member_obligations,
    get_obligation_by_id,

    submit_payment,
    confirm_payment,
    reject_payment,
    get_pending_payment_submissions,

    get_member_contributions,

    ensure_future_obligations,
get_obligations_due_on,
get_missed_obligations,
mark_due_obligations_as_missed,
get_organization_admins,

)


# ============================================================
# STATES
# ============================================================

(
    NAME,
    PHONE,
    MAIN_MENU,
    JOIN_CODE,
    ORG_NAME,
    ORGANIZATION_SELECTION,
    ORG_MENU,

    SCHEME_NAME,
    SCHEME_AMOUNT,
    SCHEME_FREQUENCY,
    SCHEME_DUE_DAY,

    PAYMENT_METHOD,
    PAYMENT_REFERENCE,

    SETTINGS_MENU,
    SETTINGS_RENAME
) = range(15)


# ============================================================
# HELPERS
# ============================================================

def get_current_member(update):

    return get_member_by_telegram_id(
        update.effective_user.id
    )


def is_admin(member, organization):

    return (
        member["id"] ==
        organization["created_by"]
    )


# ============================================================
# SETTINGS DATABASE HELPERS
# ============================================================
# These helpers live in main.py so Settings works without requiring
# any additional changes to database.py.

def settings_rename_organization(organization_id, new_name):
    connection = get_connection()
    cursor = connection.cursor()
    cursor.execute(
        "UPDATE organizations SET name = ? WHERE id = ?",
        (new_name, organization_id)
    )
    connection.commit()
    connection.close()


def settings_update_invite_code(organization_id, new_code):
    connection = get_connection()
    cursor = connection.cursor()
    cursor.execute(
        "UPDATE organizations SET invite_code = ? WHERE id = ?",
        (new_code, organization_id)
    )
    connection.commit()
    connection.close()


def settings_get_schemes(organization_id):
    connection = get_connection()
    cursor = connection.cursor()
    cursor.execute("""
        SELECT id, organization_id, name, amount, frequency, due_day,
               COALESCE(active, 1) AS active, created_at
        FROM contribution_schemes
        WHERE organization_id = ?
        ORDER BY id ASC
    """, (organization_id,))
    rows = cursor.fetchall()
    connection.close()
    return rows


def settings_toggle_scheme(scheme_id, organization_id):
    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT active
        FROM contribution_schemes
        WHERE id = ? AND organization_id = ?
        LIMIT 1
    """, (scheme_id, organization_id))

    row = cursor.fetchone()
    if not row:
        connection.close()
        return None

    current = row["active"] if row["active"] is not None else 1
    new_active = 0 if int(current) else 1

    cursor.execute("""
        UPDATE contribution_schemes
        SET active = ?
        WHERE id = ? AND organization_id = ?
    """, (new_active, scheme_id, organization_id))

    connection.commit()
    connection.close()
    return bool(new_active)


def settings_remove_member(organization_id, member_id):
    connection = get_connection()
    cursor = connection.cursor()

    # Keep paid contribution history, but remove outstanding obligations.
    cursor.execute("""
        DELETE FROM contribution_obligations
        WHERE member_id = ?
          AND scheme_id IN (
              SELECT id FROM contribution_schemes
              WHERE organization_id = ?
          )
          AND status != 'paid'
    """, (member_id, organization_id))

    cursor.execute("""
        DELETE FROM organization_members
        WHERE organization_id = ? AND member_id = ?
    """, (organization_id, member_id))

    connection.commit()
    connection.close()


def settings_delete_organization(organization_id):
    connection = get_connection()
    cursor = connection.cursor()
    cursor.execute(
        "DELETE FROM organizations WHERE id = ?",
        (organization_id,)
    )
    connection.commit()
    connection.close()


# ============================================================
# MAIN MENU
# ============================================================


async def show_main_menu(update, context):
    context.user_data["current_screen"] = ("main_menu", None)

    await update.message.reply_text(
        tr(update, "main_menu_title"),
        reply_markup=localized_main_keyboard(update),
        parse_mode="Markdown"
    )
    return MAIN_MENU


async def send_main_menu_to_chat(bot, chat_id, language):
    """Redraw the main menu for a chat we don't have a fresh `update`
    for — used when a user switches language via /language."""
    await bot.send_message(
        chat_id=chat_id,
        text=tr_lang(language, "main_menu_title"),
        reply_markup=main_menu_keyboard(language),
        parse_mode="Markdown"
    )

# ============================================================
# LANGUAGE SUPPORT
# ============================================================

LANGUAGE_FILE = "user_languages.json"

LANGUAGES = {
    "en": "🇬🇧 English",
    "yo": "🇳🇬 Yoruba",
    "ig": "🇳🇬 Igbo",
    "ha": "🇳🇬 Hausa",
}


REG_TEXT = {
    "welcome": {
        "en": "👋 *Welcome to ContribHub!*",
        "yo": "👋 *A kaabo si ContribHub!*",
        "ig": "👋 *Nnọọ na ContribHub!*",
        "ha": "👋 *Barka da zuwa ContribHub!*",
    },
    "about": {
        "en": "ContribHub helps churches, communities, associations, cooperatives and other groups manage contributions.",
        "yo": "ContribHub n ran awọn ile ijọsin, agbegbe, ẹgbẹ, cooperatives ati awọn ajo miiran lọwọ lati ṣakoso awọn owo idasi.",
        "ig": "ContribHub na-enyere ụka, obodo, otu, cooperatives na ndị otu ndị ọzọ ijikwa onyinye.",
        "ha": "ContribHub yana taimaka wa coci, al'umma, ƙungiyoyi da sauran kungiyoyi wajen sarrafa gudummawa.",
    },
    "name": {
        "en": "👉 What is your full name?",
        "yo": "👉 Jọwọ, sọ orukọ kikun rẹ.",
        "ig": "👉 Biko, gini bụ aha gị zuru ezu?",
        "ha": "👉 Menene cikakken sunanka?",
    },
    "valid_name": {
        "en": "Please enter your full name.",
        "yo": "Jọwọ, tẹ orukọ kikun rẹ sii.",
        "ig": "Biko tinye aha gị zuru ezu.",
        "ha": "Da fatan shigar da cikakken sunanka.",
    },
    "share_phone": {
        "en": "📱 Share my phone number",
        "yo": "📱 Pin nọmba foonu mi",
        "ig": "📱 Kekọrịta nọmba ekwentị m",
        "ha": "📱 Raba lambar wayata",
    },
    "nice": {
        "en": "Nice to meet you, {name}! 👋\n\nPlease share your phone number.",
        "yo": "Inu mi dun lati pade rẹ, {name}! 👋\n\nJọwọ pin nọmba foonu rẹ.",
        "ig": "Ọ dị mma izute gị, {name}! 👋\n\nBiko kekọrịta nọmba ekwentị gị.",
        "ha": "Na ji daɗin haɗuwa da kai, {name}! 👋\n\nDa fatan raba lambar wayarka.",
    },
    "invalid_phone": {
        "en": "Please enter a valid phone number.",
        "yo": "Jọwọ tẹ nọmba foonu to wulo sii.",
        "ig": "Biko tinye nọmba ekwentị ziri ezi.",
        "ha": "Da fatan shigar da ingantacciyar lambar waya.",
    },
    "registered": {
        "en": "🎉 *Registration successful!*\n\nYour ContribHub account is ready.",
        "yo": "🎉 *Iforukọsilẹ ti ṣaṣeyọri!*\n\nAkọọlẹ ContribHub rẹ ti ṣetan.",
        "ig": "🎉 *Ndebanye aha gara nke ọma!*\n\nAkaụntụ ContribHub gị adịla njikere.",
        "ha": "🎉 *An yi rajista cikin nasara!*\n\nAsusun ContribHub ɗinka ya shirya.",
    },
    "registration_error": {
        "en": "Something went wrong while registering.",
        "yo": "Ohun kan ko ṣiṣẹ lakoko iforukọsilẹ.",
        "ig": "Ihe adịghị mma mere mgbe a na-edebanye aha.",
        "ha": "Wani abu ya faru yayin yin rajista.",
    },
    "account_missing": {
        "en": "Your account could not be found.",
        "yo": "A ko ri akọọlẹ rẹ.",
        "ig": "Enweghị ike ịchọta akaụntụ gị.",
        "ha": "Ba a sami asusunka ba.",
    },
    "main_menu_title": {
        "en": "🏠 *ContribHub*\n\nWhat would you like to do?",
        "yo": "🏠 *ContribHub*\n\nKini o fẹ́ ṣe?",
        "ig": "🏠 *ContribHub*\n\nKedu ihe ị chọrọ ime?",
        "ha": "🏠 *ContribHub*\n\nMe kake son yi?",
    },
    "my_orgs": {
        "en": "🏢 My Organizations",
        "yo": "🏢 Awọn ẹgbẹ mi",
        "ig": "🏢 Ndị otu m",
        "ha": "🏢 Ƙungiyoyina",
    },
    "join_org": {
        "en": "🔗 Join an Organization",
        "yo": "🔗 Darapọ mọ ẹgbẹ kan",
        "ig": "🔗 Sonyere otu",
        "ha": "🔗 Shiga ƙungiya",
    },
    "create_org": {
        "en": "➕ Create an Organization",
        "yo": "➕ Ṣẹda ẹgbẹ kan",
        "ig": "➕ Mepụta otu",
        "ha": "➕ Ƙirƙiri ƙungiya",
    },
    "main_menu": {
        "en": "🏠 Main Menu",
        "yo": "🏠 Akojọ akọkọ",
        "ig": "🏠 Nchịkọta mbụ",
        "ha": "🏠 Babban menu",
    },
    "choose_menu": {
        "en": "Please choose an option from the menu.",
        "yo": "Jọwọ yan aṣayan kan ninu akojọ.",
        "ig": "Biko họrọ otu nhọrọ na nchịkọta.",
        "ha": "Da fatan zaɓi wani zaɓi daga menu.",
    },
    "my_orgs_title": {
        "en": "🏢 *My Organizations*",
        "yo": "🏢 *Awọn ẹgbẹ mi*",
        "ig": "🏢 *Ndị otu m*",
        "ha": "🏢 *Ƙungiyoyina*",
    },
    "no_orgs": {
        "en": "You haven't joined any organization yet.",
        "yo": "O ko ti darapọ mọ ẹgbẹ kankan sibẹ.",
        "ig": "Ị sonyebeghị n'otu ọ bụla.",
        "ha": "Ba ka shiga kowace ƙungiya ba tukuna.",
    },
    "select_org": {
        "en": "Select an organization:",
        "yo": "Yan ẹgbẹ kan:",
        "ig": "Họrọ otu:",
        "ha": "Zaɓi ƙungiya:",
    },
    "join_prompt": {
        "en": "🔗 *Join an Organization*\n\nEnter the organization's invite code.",
        "yo": "🔗 *Darapọ mọ ẹgbẹ kan*\n\nTẹ koodu ìkésí ẹgbẹ naa sii.",
        "ig": "🔗 *Sonyere otu*\n\nTinye koodu ịkpọ òkù nke otu ahụ.",
        "ha": "🔗 *Shiga ƙungiya*\n\nShigar da lambar gayyatar ƙungiyar.",
    },
    "create_prompt": {
        "en": "➕ *Create an Organization*\n\nEnter the organization name.",
        "yo": "➕ *Ṣẹda ẹgbẹ kan*\n\nTẹ orukọ ẹgbẹ naa sii.",
        "ig": "➕ *Mepụta otu*\n\nTinye aha otu ahụ.",
        "ha": "➕ *Ƙirƙiri ƙungiya*\n\nShigar da sunan ƙungiyar.",
    },
    "invalid_org_name": {
        "en": "Please enter a valid organization name.",
        "yo": "Jọwọ tẹ orukọ ẹgbẹ to wulo sii.",
        "ig": "Biko tinye aha otu ziri ezi.",
        "ha": "Da fatan shigar da ingantaccen sunan ƙungiya.",
    },
    "created": {
        "en": "🎉 *Organization created successfully!*\n\n🏢 {name}\n\n🔑 Invite Code:\n\n`{code}`\n\nShare this code with people you want to join.",
        "yo": "🎉 *A ṣẹda ẹgbẹ naa ni aṣeyọri!*\n\n🏢 {name}\n\n🔑 Koodu ìkésí:\n\n`{code}`\n\nPin koodu yii pẹlu awọn eniyan ti o fẹ ki wọn darapọ.",
        "ig": "🎉 *E mepụtala otu ahụ nke ọma!*\n\n🏢 {name}\n\n🔑 Koodu ịkpọ òkù:\n\n`{code}`\n\nKekọrịta koodu a na ndị ị chọrọ ka ha sonyere.",
        "ha": "🎉 *An ƙirƙiri ƙungiyar cikin nasara!*\n\n🏢 {name}\n\n🔑 Lambar gayyata:\n\n`{code}`\n\nRaba wannan lambar da mutanen da kake so su shiga.",
    },
    "create_error": {
        "en": "Something went wrong while creating the organization.",
        "yo": "Ohun kan ko ṣiṣẹ lakoko ṣiṣẹda ẹgbẹ naa.",
        "ig": "Ihe adịghị mma mere mgbe a na-emepụta otu.",
        "ha": "Wani abu ya faru yayin ƙirƙirar ƙungiyar.",
    },
    "invalid_code": {
        "en": "❌ Invalid invite code.\n\nPlease check the code and try again.",
        "yo": "❌ Koodu ìkésí ko tọ.\n\nJọwọ ṣayẹwo koodu naa ki o tun gbiyanju.",
        "ig": "❌ Koodu ịkpọ òkù ezighi ezi.\n\nBiko lelee koodu ahụ ma nwaa ọzọ.",
        "ha": "❌ Lambar gayyata ba daidai ba ce.\n\nDa fatan duba lambar kuma ka sake gwadawa.",
    },
    "joined": {
        "en": "🎉 *You've joined the organization!*\n\n🏢 {name}",
        "yo": "🎉 *O ti darapọ mọ ẹgbẹ naa!*\n\n🏢 {name}",
        "ig": "🎉 *Ị sonyela n'otu ahụ!*\n\n🏢 {name}",
        "ha": "🎉 *Ka shiga ƙungiyar!*\n\n🏢 {name}",
    },

    # --------------------------------------------------------
    # LANGUAGE SELECTION (merged in from the old LANGUAGE_TEXT
    # dict — kept as one source of truth to avoid drift)
    # --------------------------------------------------------
    "language_choose": {
        "en": "🌍 *Choose your language*\n\nPlease select your preferred language:",
        "yo": "🌍 *Choose your language*\n\nPlease select your preferred language:",
        "ig": "🌍 *Choose your language*\n\nPlease select your preferred language:",
        "ha": "🌍 *Choose your language*\n\nPlease select your preferred language:",
    },
    "language_saved": {
        "en": "✅ Language saved: *English*",
        "yo": "✅ A ti fipamọ ede rẹ: *Yoruba*",
        "ig": "✅ Ahọpụtala asụsụ gị: *Igbo*",
        "ha": "✅ An adana harshenka: *Hausa*",
    },
    "send_start_to_continue": {
        "en": "Send /start to continue.",
        "yo": "Jọwọ tẹ /start lati tẹsiwaju.",
        "ig": "Biko pị /start iji gaa n'ihu.",
        "ha": "Da fatan danna /start don ci gaba.",
    },

    # --------------------------------------------------------
    # ORGANIZATION DASHBOARD
    # --------------------------------------------------------
    "org_not_found": {
        "en": "❌ Organization not found.",
        "yo": "❌ A ko ri ẹgbẹ yii.",
        "ig": "❌ Achọtaghị otu a.",
        "ha": "❌ Ba a sami ƙungiyar ba.",
    },
    "invalid_member": {
        "en": "❌ Invalid member.",
        "yo": "❌ Ọmọ ẹgbẹ́ tí kò tọ́.",
        "ig": "❌ Onye otu na-ezighị ezi.",
        "ha": "❌ Memba mara inganci.",
    },
    "member_not_found": {
        "en": "❌ Member not found.",
        "yo": "❌ A kò rí ọmọ ẹgbẹ́ yìí.",
        "ig": "❌ Achọtaghị onye otu a.",
        "ha": "❌ Ba a sami memba ba.",
    },
    "admin_role_label": {
        "en": "👑 Organization Administrator",
        "yo": "👑 Alábòójútó Ẹgbẹ́",
        "ig": "👑 Onye Nchịkwa Otu",
        "ha": "👑 Shugaban Ƙungiya",
    },
    "admin_dashboard_prompt": {
        "en": "What would you like to manage?",
        "yo": "Kini o fẹ́ ṣàkóso?",
        "ig": "Gịnị ka ị chọrọ ijikwa?",
        "ha": "Me kake so ka kula?",
    },
    "member_role_label": {
        "en": "👤 Organization Member",
        "yo": "👤 Ọmọ Ẹgbẹ́",
        "ig": "👤 Onye Otu",
        "ha": "👤 Memban Ƙungiya",
    },
    "member_dashboard_prompt": {
        "en": "What would you like to view?",
        "yo": "Kini o fẹ́ wò?",
        "ig": "Gịnị ka ị chọrọ ile?",
        "ha": "Me kake so ka gani?",
    },
    "btn_create_contribution": {
        "en": "➕ Create Contribution",
        "yo": "➕ Ṣẹda Idasi",
        "ig": "➕ Mepụta Onyinye",
        "ha": "➕ Ƙirƙiri Gudummawa",
    },
    "btn_members": {
        "en": "👥 Members",
        "yo": "👥 Awọn ọmọ ẹgbẹ́",
        "ig": "👥 Ndị otu",
        "ha": "👥 Membobi",
    },
    "btn_contributions": {
        "en": "💰 Contributions",
        "yo": "💰 Awọn idasi",
        "ig": "💰 Onyinye",
        "ha": "💰 Gudummawa",
    },
    "btn_reports": {
        "en": "📊 Reports",
        "yo": "📊 Àwọn Ìjábọ̀",
        "ig": "📊 Akụkọ",
        "ha": "📊 Rahotanni",
    },
    "btn_settings": {
        "en": "⚙️ Settings",
        "yo": "⚙️ Ètò",
        "ig": "⚙️ Ntọala",
        "ha": "⚙️ Saitunan",
    },
    "btn_switch_org": {
        "en": "🔄 Switch Organization",
        "yo": "🔄 Yi Ẹgbẹ́ pada",
        "ig": "🔄 Gbanwee Otu",
        "ha": "🔄 Canza Ƙungiya",
    },
    "btn_my_contributions": {
        "en": "💰 My Contributions",
        "yo": "💰 Awọn idasi mi",
        "ig": "💰 Onyinye m",
        "ha": "💰 Gudummawata",
    },
    "btn_outstanding": {
        "en": "📅 Outstanding",
        "yo": "📅 Àwọn tí ó ṣẹ́kù",
        "ig": "📅 Ndị fọdụrụ",
        "ha": "📅 Wanda Ya Rage",
    },
    "btn_my_history": {
        "en": "📊 My History",
        "yo": "📊 Ìtàn mi",
        "ig": "📊 Akụkọ m",
        "ha": "📊 Tarihina",
    },
    "admin_only": {
        "en": "❌ Only the administrator can do this.",
        "yo": "❌ Àlábòójútó nìkan ni ó lè ṣe èyí.",
        "ig": "❌ Naanị onye nchịkwa nwere ike ime nke a.",
        "ha": "❌ Shugaba kaɗai ne zai iya yin wannan.",
    },
    "payment_already_processed": {
        "en": "⚠️ This payment has already been handled by another action — no change was made.",
        "yo": "⚠️ Owó yìí ti jẹ́ mímú tán tẹ́lẹ̀ — kò sí ohun tí a yí padà.",
        "ig": "⚠️ Ejirila ego a mee ihe na mbụ — enweghị mgbanwe e mere.",
        "ha": "⚠️ An riga an sarrafa wannan kuɗin — babu wani canji da aka yi.",
    },

    # --------------------------------------------------------
    # CREATE CONTRIBUTION SCHEME
    # --------------------------------------------------------
    "create_contribution_prompt": {
        "en": "➕ *Create Contribution*\n\nWhat should this contribution be called?\n\nExample:\nWeekly Welfare",
        "yo": "➕ *Ṣẹda Idasi*\n\nKí ni orúkọ tí o fẹ́ pè idasi yìí?\n\nÀpẹẹrẹ:\nOwo Ìrànlọ́wọ́ Ọ̀sọ̀ọ̀sẹ̀",
        "ig": "➕ *Mepụta Onyinye*\n\nKedu aha ị chọrọ ịkpọ onyinye a?\n\nỌmụmaatụ:\nEnyemaka Kwa Izu",
        "ha": "➕ *Ƙirƙiri Gudummawa*\n\nMe za a kira wannan gudummawa?\n\nMisali:\nTaimakon Mako-mako",
    },
    "invalid_scheme_name": {
        "en": "Please enter a valid contribution name.",
        "yo": "Jọwọ tẹ orúkọ idasi tó tọ́ sí i.",
        "ig": "Biko tinye aha onyinye ziri ezi.",
        "ha": "Da fatan shigar da sunan gudummawa mai inganci.",
    },
    "scheme_amount_prompt": {
        "en": "💰 How much should members contribute?\n\nExample:\n`500`",
        "yo": "💰 Èló ni àwọn ọmọ ẹgbẹ́ yóò dá sí?\n\nÀpẹẹrẹ:\n`500`",
        "ig": "💰 Ego ole ka ndị otu ga-enye?\n\nỌmụmaatụ:\n`500`",
        "ha": "💰 Nawa ne membobi za su bayar?\n\nMisali:\n`500`",
    },
    "invalid_amount": {
        "en": "Please enter a valid amount.",
        "yo": "Jọwọ tẹ iye owó tó tọ́ sí i.",
        "ig": "Biko tinye ego ziri ezi.",
        "ha": "Da fatan shigar da adadin da ya dace.",
    },
    "scheme_frequency_prompt": {
        "en": "💵 Amount: ₦{amount}\n\nHow often should members contribute?",
        "yo": "💵 Iye owó: ₦{amount}\n\nBí wo ni àwọn ọmọ ẹgbẹ́ yóò ṣe máa dá sí?",
        "ig": "💵 Ego: ₦{amount}\n\nOlee ugboro ndị otu ga-enye?",
        "ha": "💵 Adadi: ₦{amount}\n\nSau nawa membobi za su bayar?",
    },
    "freq_weekly": {
        "en": "📅 Weekly",
        "yo": "📅 Ọ̀sọ̀ọ̀sẹ̀",
        "ig": "📅 Kwa Izu",
        "ha": "📅 Mako-mako",
    },
    "freq_monthly": {
        "en": "🗓️ Monthly",
        "yo": "🗓️ Oṣooṣù",
        "ig": "🗓️ Kwa Ọnwa",
        "ha": "🗓️ Wata-wata",
    },
    "freq_onetime": {
        "en": "1️⃣ One-time",
        "yo": "1️⃣ Ẹ̀ẹ̀kan",
        "ig": "1️⃣ Otu mgbe",
        "ha": "1️⃣ Sau ɗaya",
    },
    "invalid_frequency": {
        "en": "Please select Weekly, Monthly or One-time.",
        "yo": "Jọwọ yan Ọ̀sọ̀ọ̀sẹ̀, Oṣooṣù tàbí Ẹ̀ẹ̀kan.",
        "ig": "Biko họrọ Kwa Izu, Kwa Ọnwa ma ọ bụ Otu mgbe.",
        "ha": "Da fatan zaɓi Mako-mako, Wata-wata ko Sau ɗaya.",
    },
    "weekly_due_prompt": {
        "en": "Which day is the contribution due?",
        "yo": "Ọjọ́ wo ni idasi náà máa ṣẹlẹ̀?",
        "ig": "Kedu ụbọchị onyinye ahụ ga-abụ?",
        "ha": "Wanne rana gudummawa take?",
    },
    "invalid_day": {
        "en": "Please select a valid day.",
        "yo": "Jọwọ yan ọjọ́ tó tọ́.",
        "ig": "Biko họrọ ụbọchị ziri ezi.",
        "ha": "Da fatan zaɓi rana mai kyau.",
    },
    "monthly_due_prompt": {
        "en": "Which day of the month is it due?\n\nEnter a number from 1 to 31.\n\nExample: `25`",
        "yo": "Ọjọ́ wo nínú oṣù ni ó máa ṣẹlẹ̀?\n\nTẹ nọ́mbà kan láti 1 sí 31.\n\nÀpẹẹrẹ: `25`",
        "ig": "Kedu ụbọchị nke ọnwa ka ọ ga-abụ?\n\nTinye nọmba site na 1 ruo 31.\n\nỌmụmaatụ: `25`",
        "ha": "Wace rana ce a cikin wata?\n\nShigar da lamba daga 1 zuwa 31.\n\nMisali: `25`",
    },
    "invalid_month_day": {
        "en": "Please enter a number between 1 and 31.",
        "yo": "Jọwọ tẹ nọ́mbà láàrin 1 sí 31.",
        "ig": "Biko tinye nọmba dị n'agbata 1 na 31.",
        "ha": "Da fatan shigar da lamba tsakanin 1 zuwa 31.",
    },
    "scheme_created": {
        "en": "🎉 *Contribution created successfully!*\n\n━━━━━━━━━━━━━━━━━━\n📝 {name}\n💵 ₦{amount}\n🔄 {frequency}\n📅 {due_day}\n━━━━━━━━━━━━━━━━━━\n\n👥 Obligations created for *{count} member(s)*.",
        "yo": "🎉 *A ṣẹ̀dá idasi ní àṣeyọrí!*\n\n━━━━━━━━━━━━━━━━━━\n📝 {name}\n💵 ₦{amount}\n🔄 {frequency}\n📅 {due_day}\n━━━━━━━━━━━━━━━━━━\n\n👥 A ti ṣẹ̀dá ojúṣe fún *ọmọ ẹgbẹ́ {count}*.",
        "ig": "🎉 *E mepụtala onyinye nke ọma!*\n\n━━━━━━━━━━━━━━━━━━\n📝 {name}\n💵 ₦{amount}\n🔄 {frequency}\n📅 {due_day}\n━━━━━━━━━━━━━━━━━━\n\n👥 E mepụtaara *ndị otu {count}* ọrụ.",
        "ha": "🎉 *An ƙirƙiri gudummawa cikin nasara!*\n\n━━━━━━━━━━━━━━━━━━\n📝 {name}\n💵 ₦{amount}\n🔄 {frequency}\n📅 {due_day}\n━━━━━━━━━━━━━━━━━━\n\n👥 An ƙirƙiri wajibi ga *membobi {count}*.",
    },
    "scheme_save_error": {
        "en": "Something went wrong while creating the contribution.",
        "yo": "Ohun kan kò ṣiṣẹ́ nígbà tí à ń ṣẹ̀dá idasi náà.",
        "ig": "Ihe adịghị mma mere mgbe a na-emepụta onyinye ahụ.",
        "ha": "Wani abu ya faru yayin ƙirƙirar gudummawar.",
    },

    # --------------------------------------------------------
    # MEMBERS LIST / MEMBER PROFILE
    # --------------------------------------------------------
    "members_title": {
        "en": "👥 *Members — {org}*",
        "yo": "👥 *Àwọn ọmọ ẹgbẹ́ — {org}*",
        "ig": "👥 *Ndị otu — {org}*",
        "ha": "👥 *Membobi — {org}*",
    },
    "no_members": {
        "en": "No members have joined yet.",
        "yo": "Kò sí ọmọ ẹgbẹ́ tí ó ti dàpọ̀ mọ́ ọn síbẹ̀.",
        "ig": "Ọ dịbeghị onye otu sonyeere.",
        "ha": "Babu memba da ya shiga tukuna.",
    },
    "members_summary": {
        "en": "Total members: *{count}*\n\n🟢 No outstanding issue\n🟡 Pending\n🔴 Has missed contribution\n⚪ No contribution record yet\n\nTap a member to view their details.",
        "yo": "Àpapọ̀ ọmọ ẹgbẹ́: *{count}*\n\n🟢 Kò sí ìṣòro\n🟡 Ó ń dúró\n🔴 Ó ti pàdánù idasi\n⚪ Kò sí ìtàn idasi síbẹ̀\n\nTẹ orúkọ ọmọ ẹgbẹ́ láti wo àlàyé wọn.",
        "ig": "Ndị otu niile: *{count}*\n\n🟢 Enweghị nsogbu\n🟡 Na-eche\n🔴 Ehiwo onyinye\n⚪ Enwebeghị ndekọ onyinye\n\nPịa aha onye otu iji lee nkọwa ha.",
        "ha": "Jimillar membobi: *{count}*\n\n🟢 Babu matsala\n🟡 Ana jira\n🔴 Ya rasa gudummawa\n⚪ Babu bayanan gudummawa tukuna\n\nDanna sunan memba don ganin bayanansu.",
    },
    "back_to_members": {
        "en": "⬅️ Back to Members",
        "yo": "⬅️ Padà sí Àwọn Ọmọ Ẹgbẹ́",
        "ig": "⬅️ Laghachi na Ndị Otu",
        "ha": "⬅️ Koma zuwa Membobi",
    },
    "member_profile_header": {
        "en": "👤 *{name}*\n\n📊 *Contribution Overview*\n━━━━━━━━━━━━━━━━━━\nTotal records: {total}\n🟢 Paid: {paid}\n🟡 Pending: {pending}\n🔴 Missed: {missed}\n📈 Payment rate: {rate}%\n\n",
        "yo": "👤 *{name}*\n\n📊 *Àlàyé Idasi*\n━━━━━━━━━━━━━━━━━━\nÀpapọ̀: {total}\n🟢 Tí a san: {paid}\n🟡 Tí ń dúró: {pending}\n🔴 Tí ó pàdánù: {missed}\n📈 Ìwọ̀n sísan: {rate}%\n\n",
        "ig": "👤 *{name}*\n\n📊 *Nkọwa Onyinye*\n━━━━━━━━━━━━━━━━━━\nOnu ọgụgụ: {total}\n🟢 Akwụọla: {paid}\n🟡 Na-eche: {pending}\n🔴 Ehiwo: {missed}\n📈 Ọnụego ịkwụ ụgwọ: {rate}%\n\n",
        "ha": "👤 *{name}*\n\n📊 *Bayanin Gudummawa*\n━━━━━━━━━━━━━━━━━━\nJimlar bayanai: {total}\n🟢 An biya: {paid}\n🟡 Ana jira: {pending}\n🔴 An rasa: {missed}\n📈 Adadin biya: {rate}%\n\n",
    },
    "recent_contributions_header": {
        "en": "📋 *Recent Contributions*\n━━━━━━━━━━━━━━━━━━\n",
        "yo": "📋 *Àwọn Idasi Tuntun*\n━━━━━━━━━━━━━━━━━━\n",
        "ig": "📋 *Onyinye Ọhụrụ*\n━━━━━━━━━━━━━━━━━━\n",
        "ha": "📋 *Sabbin Gudummawa*\n━━━━━━━━━━━━━━━━━━\n",
    },
    "no_contribution_records": {
        "en": "No contribution records yet.",
        "yo": "Kò sí ìtàn idasi síbẹ̀.",
        "ig": "Enwebeghị ndekọ onyinye.",
        "ha": "Babu bayanan gudummawa tukuna.",
    },
    "status_paid": {
        "en": "🟢 Paid", "yo": "🟢 Tí a san", "ig": "🟢 Akwụọla", "ha": "🟢 An biya",
    },
    "status_missed": {
        "en": "🔴 Missed", "yo": "🔴 Tí ó pàdánù", "ig": "🔴 Ehiwo", "ha": "🔴 An rasa",
    },
    "status_submitted": {
        "en": "🔵 Submitted", "yo": "🔵 Tí a fi ránṣẹ́", "ig": "🔵 Ezitela", "ha": "🔵 An aika",
    },
    "status_pending": {
        "en": "🟡 Pending", "yo": "🟡 Ó ń dúró", "ig": "🟡 Na-eche", "ha": "🟡 Ana jira",
    },
    "status_payment_submitted_full": {
        "en": "🔵 Payment Submitted", "yo": "🔵 Owó Tí A Fi Ránṣẹ́", "ig": "🔵 E Zitere Ego", "ha": "🔵 An Aika Kuɗi",
    },

    # --------------------------------------------------------
    # PAYMENT SUBMISSIONS (ADMIN REVIEW)
    # --------------------------------------------------------
    "payment_submissions_title": {
        "en": "💰 *Payment Submissions*\n\nThere are no payments waiting for verification.",
        "yo": "💰 *Àwọn Owó Tí A Fi Ránṣẹ́*\n\nKò sí owó tí ó ń dúró de ìmúdájú.",
        "ig": "💰 *Ego E Zitere*\n\nEnweghị ego na-eche nkwenye.",
        "ha": "💰 *Kuɗin da Aka Aika*\n\nBabu kuɗin da ake jira a tabbatar.",
    },
    "submission_detail": {
        "en": "💰 *Payment Submission*\n\n👤 {name}\n📝 {scheme}\n💵 ₦{amount}\n📅 Due: {due_date}\n💳 Method: {method}\n🔖 Reference: {reference}",
        "yo": "💰 *Owó Tí A Fi Ránṣẹ́*\n\n👤 {name}\n📝 {scheme}\n💵 ₦{amount}\n📅 Ọjọ́: {due_date}\n💳 Ọ̀nà: {method}\n🔖 Ìtọ́kasí: {reference}",
        "ig": "💰 *Ego E Zitere*\n\n👤 {name}\n📝 {scheme}\n💵 ₦{amount}\n📅 Ụbọchị: {due_date}\n💳 Ụzọ: {method}\n🔖 Ntụaka: {reference}",
        "ha": "💰 *Kuɗin da Aka Aika*\n\n👤 {name}\n📝 {scheme}\n💵 ₦{amount}\n📅 Ranar biya: {due_date}\n💳 Hanya: {method}\n🔖 Lambar tunani: {reference}",
    },
    "btn_confirm": {
        "en": "✅ Confirm", "yo": "✅ Jẹ́rìí sí i", "ig": "✅ Kwenye", "ha": "✅ Tabbatar",
    },
    "btn_reject": {
        "en": "❌ Reject", "yo": "❌ Kọ̀", "ig": "❌ Jụ", "ha": "❌ Ƙi",
    },
    "reports_placeholder": {
        "en": "📊 *Reports*\n\nFull contribution reports will be added in the next stage.",
        "yo": "📊 *Ìjábọ̀*\n\nÌjábọ̀ kíkún nípa idasi yóò dé ní ìgbésẹ̀ tí ń bọ̀.",
        "ig": "📊 *Akụkọ*\n\nAkụkọ onyinye zuru ezu ga-abịa n'oge na-abịa.",
        "ha": "📊 *Rahotanni*\n\nCikakken rahoton gudummawa zai zo a matakin gaba.",
    },
    "settings_placeholder": {
        "en": "⚙️ *Organization Settings*\n\nSettings will be added later.",
        "yo": "⚙️ *Ètò Ẹgbẹ́*\n\nÀwọn ètò yóò dé lẹ́yìn-nà.",
        "ig": "⚙️ *Ntọala Otu*\n\nA ga-agbakwunye ntọala mgbe e mesịrị.",
        "ha": "⚙️ *Saitunan Ƙungiya*\n\nZa a ƙara saitunan daga baya.",
    },

    # --------------------------------------------------------
    # MEMBER OBLIGATIONS
    # --------------------------------------------------------
    "no_obligations": {
        "en": "🎉 You have no contribution obligations to display.",
        "yo": "🎉 O kò ní ojúṣe idasi kankan lọ́wọ́lọ́wọ́.",
        "ig": "🎉 Ị nweghị ọrụ onyinye ọ bụla igosi.",
        "ha": "🎉 Ba ka da wani wajibin gudummawa da za a nuna.",
    },
    "obligation_card": {
        "en": "📝 *{scheme}*\n\n💵 Amount: ₦{amount}\n📅 Due: {due_date}\n📌 Status: {status}\n",
        "yo": "📝 *{scheme}*\n\n💵 Iye owó: ₦{amount}\n📅 Ọjọ́: {due_date}\n📌 Ipò: {status}\n",
        "ig": "📝 *{scheme}*\n\n💵 Ego: ₦{amount}\n📅 Ụbọchị: {due_date}\n📌 Ọnọdụ: {status}\n",
        "ha": "📝 *{scheme}*\n\n💵 Adadi: ₦{amount}\n📅 Ranar biya: {due_date}\n📌 Matsayi: {status}\n",
    },
    "btn_i_paid": {
        "en": "✅ I Paid", "yo": "✅ Mo ti san", "ig": "✅ Akwụọla m", "ha": "✅ Na biya",
    },

    # --------------------------------------------------------
    # PAYMENT FLOW (MEMBER)
    # --------------------------------------------------------
    "obligation_not_found": {
        "en": "❌ Contribution obligation not found.",
        "yo": "❌ A kò rí ojúṣe idasi yìí.",
        "ig": "❌ Achọtaghị ọrụ onyinye a.",
        "ha": "❌ Ba a sami wajibin gudummawa ba.",
    },
    "not_your_obligation": {
        "en": "❌ This contribution does not belong to you.",
        "yo": "❌ Idasi yìí kì í ṣe tìrẹ.",
        "ig": "❌ Onyinye a abụghị nke gị.",
        "ha": "❌ Wannan gudummawar ba naka ba ne.",
    },
    "payment_method_question": {
        "en": "💳 *How did you make this payment?*",
        "yo": "💳 *Báwo ni o ṣe san owó yìí?*",
        "ig": "💳 *Kedu ka i si kwụọ ụgwọ a?*",
        "ha": "💳 *Ta yaya ka biya wannan kuɗin?*",
    },
    "pay_cash": {
        "en": "💵 Cash", "yo": "💵 Owó lọ́wọ́", "ig": "💵 Ego Aka", "ha": "💵 Kuɗi",
    },
    "pay_bank": {
        "en": "🏦 Bank Transfer", "yo": "🏦 Ìfìránṣẹ́ Báńkì", "ig": "🏦 Nnyefe Ụlọ Akụ", "ha": "🏦 Canja Wurin Banki",
    },
    "pay_other": {
        "en": "📱 Other", "yo": "📱 Òmíràn", "ig": "📱 Ọzọ", "ha": "📱 Wani",
    },
    "invalid_payment_method": {
        "en": "Please choose a payment method.",
        "yo": "Jọwọ yan ọ̀nà ìsanwó.",
        "ig": "Biko họrọ ụzọ ịkwụ ụgwọ.",
        "ha": "Da fatan zaɓi hanyar biya.",
    },
    "payment_reference_prompt": {
        "en": "🔖 *Payment Reference*\n\nEnter a payment reference, receipt number, or short description.\n\nIf you paid by cash, you can type:\n`Cash payment`",
        "yo": "🔖 *Ìtọ́kasí Ìsanwó*\n\nTẹ ìtọ́kasí owó, nọ́mbà rẹ́síìtì, tàbí àlàyé kúkúrú sí i.\n\nBí o bá san lọ́wọ́, o lè kọ:\n`Cash payment`",
        "ig": "🔖 *Ntụaka Ịkwụ Ụgwọ*\n\nTinye ntụaka ụgwọ, nọmba akwụkwọ ego, ma ọ bụ nkọwa dị mkpụmkpụ.\n\nỌ bụrụ na ị kwụrụ ụgwọ ego aka, i nwere ike ide:\n`Cash payment`",
        "ha": "🔖 *Lambar Tunani ta Biya*\n\nShigar da lambar tunani, lambar rasit, ko taƙaitaccen bayani.\n\nIdan ka biya da kuɗi, za ka iya rubuta:\n`Cash payment`",
    },
    "payment_flow_error": {
        "en": "Something went wrong. Please try again.",
        "yo": "Ohun kan kò ṣiṣẹ́. Jọwọ tún gbìyànjú.",
        "ig": "Ihe adịghị mma mere. Biko nwaa ọzọ.",
        "ha": "Wani abu ya faru. Da fatan sake gwadawa.",
    },
    "payment_already_submitted": {
        "en": "⚠️ This payment has already been submitted or processed.",
        "yo": "⚠️ Owó yìí ti jẹ́ fífi ránṣẹ́ tàbí ṣíṣe àyẹ̀wò rẹ̀ tẹ́lẹ̀.",
        "ig": "⚠️ Ezitela ego a ma ọ bụ ahazila ya ugbua.",
        "ha": "⚠️ An riga an aika ko sarrafa wannan kuɗin.",
    },
    "payment_submitted_success": {
        "en": "🔵 *Payment submitted!*\n\nYour payment has been sent to the organization administrator for verification.\n\nYou'll see it as *Paid* once it is confirmed.",
        "yo": "🔵 *Owó ti fi ránṣẹ́!*\n\nA ti fi owó rẹ ránṣẹ́ sí àlábòójútó ẹgbẹ́ fún ìmúdájú.\n\nYóò farahàn gẹ́gẹ́ bí *Tí a san* nígbà tí a bá jẹ́rìí sí i.",
        "ig": "🔵 *Ezitela ego!*\n\nEzitela ego gị nye onye nchịkwa otu iji kwenye ya.\n\nỊ ga-ahụ ya dịka *Akwụọla* mgbe e kwenyesịrị ya.",
        "ha": "🔵 *An aika kuɗi!*\n\nAn aika kuɗin ka zuwa ga shugaban ƙungiya don tabbatarwa.\n\nZa ka ga shi a matsayin *An biya* da zarar an tabbatar.",
    },

    # --------------------------------------------------------
    # PAYMENT CONFIRM / REJECT (ADMIN)
    # --------------------------------------------------------
    "payment_record_not_found": {
        "en": "Payment record not found.",
        "yo": "A kò rí ìtàn owó yìí.",
        "ig": "Achọtaghị ndekọ ego.",
        "ha": "Ba a sami bayanin kuɗin ba.",
    },
    "verify_admin_only": {
        "en": "❌ Only the organization administrator can verify payments.",
        "yo": "❌ Àlábòójútó ẹgbẹ́ nìkan ni ó lè jẹ́rìí owó.",
        "ig": "❌ Naanị onye nchịkwa otu nwere ike ikwenye ego.",
        "ha": "❌ Shugaban ƙungiya kaɗai ne zai iya tabbatar da kuɗi.",
    },
    "payment_confirmed_admin": {
        "en": "🟢 *Payment Confirmed*\n\n👤 {name}\n📝 {scheme}\n💵 ₦{amount}\n\nThe contribution has been recorded.",
        "yo": "🟢 *A ti Jẹ́rìí sí Owó*\n\n👤 {name}\n📝 {scheme}\n💵 ₦{amount}\n\nA ti kọ idasi náà sílẹ̀.",
        "ig": "🟢 *E Kwenyela Ego*\n\n👤 {name}\n📝 {scheme}\n💵 ₦{amount}\n\nEdekọla onyinye ahụ.",
        "ha": "🟢 *An Tabbatar da Kuɗi*\n\n👤 {name}\n📝 {scheme}\n💵 ₦{amount}\n\nAn rubuta gudummawar.",
    },
    "payment_confirmed_member": {
        "en": "🟢 *Payment Confirmed!*\n\nYour ₦{amount} contribution for *{scheme}* has been confirmed.\n\nThank you! 🙌",
        "yo": "🟢 *A ti Jẹ́rìí sí Owó Rẹ!*\n\nIdasi rẹ ti ₦{amount} fún *{scheme}* ti jẹ́ ìmúdájú.\n\nA dúpẹ́! 🙌",
        "ig": "🟢 *E Kwenyela Ego Gị!*\n\nOnyinye gị nke ₦{amount} maka *{scheme}* ekwenyela.\n\nDaalụ! 🙌",
        "ha": "🟢 *An Tabbatar da Kuɗin Ka!*\n\nGudummawar ku ta ₦{amount} don *{scheme}* an tabbatar.\n\nNa gode! 🙌",
    },
    "payment_rejected_admin": {
        "en": "❌ *Payment Rejected*\n\n👤 {name}\n📝 {scheme}\n\nThe payment has been returned to Pending status.",
        "yo": "❌ *A ti Kọ Owó*\n\n👤 {name}\n📝 {scheme}\n\nA ti dá owó náà padà sí ipò Tí ń dúró.",
        "ig": "❌ *Ajụla Ego*\n\n👤 {name}\n📝 {scheme}\n\nEweghachila ego ahụ n'ọnọdụ Na-eche.",
        "ha": "❌ *An Ƙi Kuɗi*\n\n👤 {name}\n📝 {scheme}\n\nAn mayar da kuɗin zuwa matsayin Ana jira.",
    },
    "payment_rejected_member": {
        "en": "⚠️ *Payment Not Confirmed*\n\nYour payment submission for *{scheme}* was not confirmed by the administrator.\n\nPlease contact your organization administrator.",
        "yo": "⚠️ *Owó Kò Jẹ́ Ìmúdájú*\n\nOwó tí o fi ránṣẹ́ fún *{scheme}* kò jẹ́ ìmúdájú láti ọwọ́ àlábòójútó.\n\nJọwọ kàn sí àlábòójútó ẹgbẹ́ rẹ.",
        "ig": "⚠️ *Ekwenyeghị Ego*\n\nEgo i zitere maka *{scheme}* ka onye nchịkwa akwadobeghị.\n\nBiko kpọtụrụ onye nchịkwa otu gị.",
        "ha": "⚠️ *Ba a Tabbatar da Kuɗi ba*\n\nAikin kuɗin ku don *{scheme}* shugaban bai tabbatar ba.\n\nDon Allah tuntuɓi shugaban ƙungiyar ku.",
    },

    # --------------------------------------------------------
    # SCHEDULER / REMINDER MESSAGES
    # --------------------------------------------------------
    "reminder_due_today": {
        "en": "🔔 *Contribution Due Today*\n\n📝 {scheme}\n💵 ₦{amount}\n📅 Due today\n\nPlease make your contribution and tap *I Paid* when you're done.",
        "yo": "🔔 *Idasi Ọjọ́ Yìí*\n\n📝 {scheme}\n💵 ₦{amount}\n📅 Ó ń ṣẹlẹ̀ lónìí\n\nJọwọ san idasi rẹ kí o sì tẹ *Mo ti san* nígbà tí o bá parí.",
        "ig": "🔔 *Onyinye Ka Ubochi Taa*\n\n📝 {scheme}\n💵 ₦{amount}\n📅 Taa ka ọ ga-abụ\n\nBiko kwụọ onyinye gị ma pịa *Akwụọla m* mgbe ị mechara.",
        "ha": "🔔 *Gudummawa ta Yau*\n\n📝 {scheme}\n💵 ₦{amount}\n📅 Yau ce ranar biya\n\nDon Allah ka biya gudummawarka sannan ka danna *Na biya* idan ka gama.",
    },
    "reminder_due_tomorrow": {
        "en": "🔔 *Contribution Reminder*\n\n📝 {scheme}\n💵 ₦{amount}\n📅 Due tomorrow\n\nPlease remember to make your contribution.",
        "yo": "🔔 *Ìránnilétí Idasi*\n\n📝 {scheme}\n💵 ₦{amount}\n📅 Ó ń ṣẹlẹ̀ ní ọ̀la\n\nJọwọ rántí láti san idasi rẹ.",
        "ig": "🔔 *Ncheta Onyinye*\n\n📝 {scheme}\n💵 ₦{amount}\n📅 Echi ka ọ ga-abụ\n\nBiko cheta ịkwụ onyinye gị.",
        "ha": "🔔 *Tunatarwa game da Gudummawa*\n\n📝 {scheme}\n💵 ₦{amount}\n📅 Gobe ce ranar biya\n\nDon Allah ka tuna ka biya gudummawarka.",
    },
    "reminder_missed": {
        "en": "🔴 *Contribution Missed*\n\n📝 {scheme}\n💵 ₦{amount}\n📅 Due: {due_date}\n\nYour contribution has been marked as *Missed*.",
        "yo": "🔴 *Idasi Ti Pàdánù*\n\n📝 {scheme}\n💵 ₦{amount}\n📅 Ọjọ́: {due_date}\n\nA ti sàmì sí idasi rẹ gẹ́gẹ́ bí *Tí ó pàdánù*.",
        "ig": "🔴 *Ehiwo Onyinye*\n\n📝 {scheme}\n💵 ₦{amount}\n📅 Ụbọchị: {due_date}\n\nAkọwapụtala onyinye gị dịka *Ehiwo*.",
        "ha": "🔴 *An Rasa Gudummawa*\n\n📝 {scheme}\n💵 ₦{amount}\n📅 Ranar biya: {due_date}\n\nAn yiwa gudummawarka alama a matsayin *An rasa*.",
    },

    # --------------------------------------------------------
    # CANCEL
    # --------------------------------------------------------
    "action_cancelled": {
        "en": "❌ Action cancelled.\n\nType /start to begin again.",
        "yo": "❌ A ti fagilé iṣe náà.\n\nTẹ /start láti tún bẹ̀rẹ̀.",
        "ig": "❌ Akagbuola omume ahụ.\n\nPị /start iji malite ọzọ.",
        "ha": "❌ An soke aikin.\n\nDanna /start don sake farawa.",
    },

    # --------------------------------------------------------
    # ORGANIZATION SETTINGS
    # --------------------------------------------------------
    "btn_rename_org": {
        "en": "✏️ Rename Organization",
        "yo": "✏️ Yí Orúkọ Ẹgbẹ́ padà",
        "ig": "✏️ Gbanwee Aha Otu",
        "ha": "✏️ Canza Sunan Ƙungiya",
    },
    "btn_invite_code": {
        "en": "🔑 Invite Code",
        "yo": "🔑 Koodu Ìkésí",
        "ig": "🔑 Koodu Ịkpọ Òkù",
        "ha": "🔑 Lambar Gayyata",
    },
    "btn_manage_schemes": {
        "en": "📋 Manage Contribution Schemes",
        "yo": "📋 Ṣàkóso Àwọn Idasi",
        "ig": "📋 Jikwaa Onyinye",
        "ha": "📋 Kula da Gudummawa",
    },
    "btn_remove_member": {
        "en": "👤 Remove a Member",
        "yo": "👤 Yọ Ọmọ Ẹgbẹ́ kúrò",
        "ig": "👤 Wepụ Onye Otu",
        "ha": "👤 Cire Memba",
    },
    "btn_delete_org": {
        "en": "🗑️ Delete Organization",
        "yo": "🗑️ Pa Ẹgbẹ́ rẹ́",
        "ig": "🗑️ Hichapụ Otu",
        "ha": "🗑️ Share Ƙungiya",
    },
    "btn_back_to_dashboard": {
        "en": "⬅️ Back to Dashboard",
        "yo": "⬅️ Padà sí Dasibọ́ọ̀dù",
        "ig": "⬅️ Laghachi na Dashboard",
        "ha": "⬅️ Koma zuwa Dashboard",
    },
    "settings_menu_title": {
        "en": "⚙️ *Organization Settings — {org}*\n\nWhat would you like to do?",
        "yo": "⚙️ *Ètò Ẹgbẹ́ — {org}*\n\nKini o fẹ́ ṣe?",
        "ig": "⚙️ *Ntọala Otu — {org}*\n\nGịnị ka ị chọrọ ime?",
        "ha": "⚙️ *Saitunan Ƙungiya — {org}*\n\nMe kake so ka yi?",
    },
    "rename_prompt": {
        "en": "✏️ *Rename Organization*\n\nEnter the new organization name.",
        "yo": "✏️ *Yí Orúkọ Ẹgbẹ́ padà*\n\nTẹ orúkọ tuntun ẹgbẹ́ náà sí i.",
        "ig": "✏️ *Gbanwee Aha Otu*\n\nTinye aha ọhụrụ nke otu ahụ.",
        "ha": "✏️ *Canza Sunan Ƙungiya*\n\nShigar da sabon sunan ƙungiyar.",
    },
    "org_renamed": {
        "en": "✅ Organization renamed to *{name}*.",
        "yo": "✅ A ti yí orúkọ ẹgbẹ́ padà sí *{name}*.",
        "ig": "✅ Agbanweela aha otu ka ọ bụrụ *{name}*.",
        "ha": "✅ An canza sunan ƙungiya zuwa *{name}*.",
    },
    "invite_code_display": {
        "en": "🔑 *Invite Code*\n\n`{code}`\n\nShare this code with people you want to join. Regenerating it will make the old code stop working.",
        "yo": "🔑 *Koodu Ìkésí*\n\n`{code}`\n\nPin koodu yìí pẹ̀lú àwọn tí o fẹ́ kí wọn darapọ̀. Bí o bá ṣẹ̀dá tuntun, èyí àtijọ́ kò ní ṣiṣẹ́ mọ́.",
        "ig": "🔑 *Koodu Ịkpọ Òkù*\n\n`{code}`\n\nKekọrịta koodu a na ndị ị chọrọ ka ha sonyere. Ọ bụrụ na e mepụta ọzọ, nke ochie agaghị arụ ọrụ ọzọ.",
        "ha": "🔑 *Lambar Gayyata*\n\n`{code}`\n\nRaba wannan lambar da mutanen da kake so su shiga. Idan ka sabunta ta, tsohuwar ba za ta yi aiki ba.",
    },
    "btn_regenerate_code": {
        "en": "🔄 Regenerate Invite Code",
        "yo": "🔄 Ṣẹda Koodu Tuntun",
        "ig": "🔄 Mepụta Koodu Ọhụrụ",
        "ha": "🔄 Sabunta Lambar Gayyata",
    },
    "invite_code_regenerated": {
        "en": "✅ *New Invite Code*\n\n`{code}`\n\nThe old code no longer works.",
        "yo": "✅ *Koodu Tuntun*\n\n`{code}`\n\nÈyí àtijọ́ kò ṣiṣẹ́ mọ́.",
        "ig": "✅ *Koodu Ọhụrụ*\n\n`{code}`\n\nNke ochie anaghị arụkwa ọrụ ọzọ.",
        "ha": "✅ *Sabuwar Lambar Gayyata*\n\n`{code}`\n\nTsohuwar ba ta ƙara aiki ba.",
    },
    "schemes_manage_title": {
        "en": "📋 *Manage Contribution Schemes — {org}*\n\nTap a scheme to activate or deactivate it. Deactivating stops new obligations from being created — existing ones are unaffected.",
        "yo": "📋 *Ṣàkóso Àwọn Idasi — {org}*\n\nTẹ idasi kan láti mú ṣiṣẹ́ tàbí dá dúró. Dídádúró yóò dá ẹ̀dá ojúṣe tuntun dúró — àwọn tí ó ti wà kò ní kan.",
        "ig": "📋 *Jikwaa Onyinye — {org}*\n\nPịa onyinye iji mee ka ọ rụọ ọrụ ma ọ bụ kwụsị. Ịkwụsị ga-egbochi ọrụ ọhụrụ ịmalite — nke ndị dị ugbua agaghị emetụta ha.",
        "ha": "📋 *Kula da Gudummawa — {org}*\n\nDanna gudummawa don kunna ko kashe ta. Kashewa zai dakatar da sabbin wajibai — waɗanda ke akwai ba za su shafa ba.",
    },
    "scheme_active_label": {
        "en": "🟢 Active", "yo": "🟢 Ń ṣiṣẹ́", "ig": "🟢 Na-arụ ọrụ", "ha": "🟢 Yana Aiki",
    },
    "scheme_inactive_label": {
        "en": "⚪ Inactive", "yo": "⚪ Kò ń ṣiṣẹ́", "ig": "⚪ Anaghị arụ ọrụ", "ha": "⚪ Ba Ya Aiki",
    },
    "no_schemes": {
        "en": "No contribution schemes have been created yet.",
        "yo": "Kò sí idasi kankan tí a ti ṣẹ̀dá síbẹ̀.",
        "ig": "Emebeghị onyinye ọ bụla.",
        "ha": "Ba a ƙirƙiri wata gudummawa ba tukuna.",
    },
    "scheme_toggled_activated": {
        "en": "✅ *{name}* is now active.",
        "yo": "✅ *{name}* ń ṣiṣẹ́ báyìí.",
        "ig": "✅ *{name}* na-arụ ọrụ ugbu a.",
        "ha": "✅ *{name}* yana aiki yanzu.",
    },
    "scheme_toggled_deactivated": {
        "en": "⚪ *{name}* is now inactive — no new obligations will be created for it.",
        "yo": "⚪ *{name}* kò ń ṣiṣẹ́ mọ́ — kò ní sí ojúṣe tuntun fún un.",
        "ig": "⚪ *{name}* anaghị arụkwa ọrụ — a gaghị emepụta ọrụ ọhụrụ maka ya.",
        "ha": "⚪ *{name}* ba ya aiki yanzu — ba za a ƙirƙiri sabon wajibi gare shi ba.",
    },
    "remove_member_title": {
        "en": "👤 *Remove a Member — {org}*\n\nTap a member to remove them from the organization. Their existing contribution records are kept, but they'll lose access to this organization.",
        "yo": "👤 *Yọ Ọmọ Ẹgbẹ́ kúrò — {org}*\n\nTẹ ọmọ ẹgbẹ́ kan láti yọ wọ́n kúrò nínú ẹgbẹ́ náà. Ìtàn idasi wọn yóò dúró, ṣùgbọ́n wọn kò ní ní ààyè sí ẹgbẹ́ yìí mọ́.",
        "ig": "👤 *Wepụ Onye Otu — {org}*\n\nPịa onye otu iji wepụ ha n'otu ahụ. A ga-echekwa ndekọ onyinye ha, mana ha agaghị enwe ohere ịbanye n'otu a ọzọ.",
        "ha": "👤 *Cire Memba — {org}*\n\nDanna memba don cire su daga ƙungiyar. Za a ajiye bayanan gudummawarsu, amma ba za su sami damar shiga wannan ƙungiyar ba.",
    },
    "no_removable_members": {
        "en": "There are no other members to remove.",
        "yo": "Kò sí ọmọ ẹgbẹ́ mìíràn tí ó lè yọ kúrò.",
        "ig": "Enweghị ndị otu ọzọ ị nwere ike iwepụ.",
        "ha": "Babu wasu membobi da za a cire.",
    },
    "member_removed": {
        "en": "✅ *{name}* has been removed from the organization.",
        "yo": "✅ A ti yọ *{name}* kúrò nínú ẹgbẹ́ náà.",
        "ig": "✅ Ewepụla *{name}* n'otu ahụ.",
        "ha": "✅ An cire *{name}* daga ƙungiyar.",
    },
    "cannot_remove_self": {
        "en": "❌ You can't remove yourself as the organization administrator.",
        "yo": "❌ O kò lè yọ ara rẹ kúrò gẹ́gẹ́ bí àlábòójútó ẹgbẹ́.",
        "ig": "❌ Ị nweghị ike iwepụ onwe gị dịka onye nchịkwa otu.",
        "ha": "❌ Ba za ka iya cire kanka a matsayin shugaban ƙungiya ba.",
    },
    "delete_org_confirm_prompt": {
        "en": "🗑️ *Delete Organization*\n\nThis will permanently delete *{org}*, including all members, contribution schemes, and payment records. This cannot be undone.\n\nAre you sure?",
        "yo": "🗑️ *Pa Ẹgbẹ́ rẹ́*\n\nÈyí yóò pa *{org}* rẹ́ pátápátá, títí kan gbogbo ọmọ ẹgbẹ́, idasi, àti ìtàn owó. A kò lè dá èyí padà.\n\nṢé o dá ọ̀kan lójú?",
        "ig": "🗑️ *Hichapụ Otu*\n\nNke a ga-ehichapụ *{org}* kpamkpam, gụnyere ndị otu niile, onyinye, na ndekọ ego. Enweghị ike imegharị nke a.\n\nỊ ji n'aka?",
        "ha": "🗑️ *Share Ƙungiya*\n\nWannan zai share *{org}* har abada, ciki har da dukkan membobi, gudummawa, da bayanan biya. Ba za a iya mayar da wannan baya ba.\n\nKa tabbata?",
    },
    "btn_delete_confirm": {
        "en": "🗑️ Yes, Delete",
        "yo": "🗑️ Bẹ́ẹ̀ni, Pa á rẹ́",
        "ig": "🗑️ Ee, Hichapụ",
        "ha": "🗑️ Ee, Share",
    },
    "btn_delete_cancel": {
        "en": "✖️ Cancel",
        "yo": "✖️ Fagilé",
        "ig": "✖️ Kagbuo",
        "ha": "✖️ Soke",
    },
    "org_deleted": {
        "en": "✅ *{org}* has been deleted.",
        "yo": "✅ A ti pa *{org}* rẹ́.",
        "ig": "✅ Ehichapụla *{org}*.",
        "ha": "✅ An share *{org}*.",
    },
    "delete_cancelled": {
        "en": "Deletion cancelled.",
        "yo": "A ti fagilé pípa á rẹ́.",
        "ig": "Akagbuola nhichapụ.",
        "ha": "An soke sharewa.",
    },
}

def get_user_language(telegram_id):
    data = load_user_languages()
    language = data.get(str(telegram_id), "en")
    return language if language in LANGUAGES else "en"

def tr_lang(language, key, **kwargs):
    """Translate a key for an explicit language code (used when we don't
    have an `update`, e.g. scheduler jobs sending to a specific member)."""
    value = REG_TEXT.get(key, {}).get(language)
    if value is None:
        value = REG_TEXT.get(key, {}).get("en", key)
    return value.format(**kwargs)


def tr(update, key, **kwargs):
    language = get_user_language(update.effective_user.id)
    return tr_lang(language, key, **kwargs)


def match_choice(update, key, choice):
    """Compare an incoming button/text value against the localized value
    for `key` in the user's current language. Using this instead of a
    hardcoded English literal is what keeps menu navigation working once
    the user is on Yoruba/Igbo/Hausa."""
    language = get_user_language(update.effective_user.id)
    return choice == REG_TEXT.get(key, {}).get(language, REG_TEXT.get(key, {}).get("en"))


# Canonical (English) weekday values used for storage, mapped to a
# localized display label per language. The bot always stores/reads the
# English day name in the database; only the button label is localized.
WEEKDAYS_EN = [
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"
]

WEEKDAY_LABELS = {
    "en": WEEKDAYS_EN,
    "yo": ["Ajé", "Ìsẹ́gun", "Ọjọ́rú", "Ọjọ́bọ̀", "Ẹtì", "Àbámẹ́ta", "Àìkú"],
    "ig": ["Mọnde", "Tuzdee", "Wenezdee", "Tọọzdee", "Fraịdee", "Satọdee", "Sọndee"],
    "ha": ["Litinin", "Talata", "Laraba", "Alhamis", "Jumma'a", "Asabar", "Lahadi"],
}


def weekday_keyboard(language):
    labels = WEEKDAY_LABELS.get(language, WEEKDAYS_EN)
    return ReplyKeyboardMarkup(
        [
            [labels[0], labels[1]],
            [labels[2], labels[3]],
            [labels[4], labels[5]],
            [labels[6]],
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )


def weekday_label_to_en(language, label):
    labels = WEEKDAY_LABELS.get(language, WEEKDAYS_EN)
    if label in labels:
        return WEEKDAYS_EN[labels.index(label)]
    return None


def weekday_en_to_label(language, value):
    if value in WEEKDAYS_EN:
        return WEEKDAY_LABELS.get(language, WEEKDAYS_EN)[WEEKDAYS_EN.index(value)]
    return value

def main_menu_keyboard(language):
    return ReplyKeyboardMarkup(
        [
            [REG_TEXT["my_orgs"][language]],
            [REG_TEXT["join_org"][language]],
            [REG_TEXT["create_org"][language]],
        ],
        resize_keyboard=True
    )


def localized_main_keyboard(update):
    language = get_user_language(update.effective_user.id)
    return main_menu_keyboard(language)

def localized_orgs_empty_keyboard(update):
    language = get_user_language(update.effective_user.id)
    return ReplyKeyboardMarkup(
        [
            [REG_TEXT["join_org"][language]],
            [REG_TEXT["create_org"][language]],
            [REG_TEXT["main_menu"][language]],
        ],
        resize_keyboard=True
    )

def load_user_languages():
    try:
        path = Path(LANGUAGE_FILE)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception as error:
        print(f"Language storage error: {error}")
    return {}


def save_user_language(telegram_id, language):
    data = load_user_languages()
    data[str(telegram_id)] = language
    Path(LANGUAGE_FILE).write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


def language_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🇬🇧 English", callback_data="language:en")],
        [InlineKeyboardButton("🇳🇬 Yoruba", callback_data="language:yo")],
        [InlineKeyboardButton("🇳🇬 Igbo", callback_data="language:ig")],
        [InlineKeyboardButton("🇳🇬 Hausa", callback_data="language:ha")],
    ])


async def show_language_selection(update, context):
    text = REG_TEXT["language_choose"]["en"]
    keyboard = language_keyboard()

    if update.callback_query:
        await update.callback_query.edit_message_text(
            text,
            parse_mode="Markdown",
            reply_markup=keyboard
        )
    else:
        await update.message.reply_text(
            text,
            parse_mode="Markdown",
            reply_markup=keyboard
        )


async def language_callback(update, context):
    query = update.callback_query
    await query.answer()

    language = query.data.split(":", 1)[1]

    if language not in LANGUAGES:
        await query.edit_message_text("❌ Invalid language selection.")
        return

    user_id = update.effective_user.id
    save_user_language(user_id, language)

    await query.edit_message_text(
        REG_TEXT["language_saved"][language],
        parse_mode="Markdown"
    )

    member = get_current_member(update)
    chat_id = update.effective_chat.id

    if member:

        screen, screen_id = context.user_data.get(
            "current_screen", (None, None)
        )

        organization = (
            get_organization_by_id(screen_id)
            if screen == "org_dashboard" and screen_id
            else None
        )

        if organization:
            admin = is_admin(member, organization)
            context.user_data["is_admin"] = admin
            await send_organization_dashboard_to_chat(
                context.bot, chat_id, language, organization, admin
            )
        else:
            # Either they were on the main menu, or the org they were
            # last in no longer exists/is accessible — fall back to
            # the main menu rather than leaving them stuck.
            context.user_data["current_screen"] = ("main_menu", None)
            await send_main_menu_to_chat(context.bot, chat_id, language)

    else:
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                f"{REG_TEXT['welcome'][language]}\n\n"
                f"{REG_TEXT['name'][language]}"
            ),
            parse_mode="Markdown"
        )



async def language_command(update, context):
    await show_language_selection(update, context)


# ============================================================
# START
# ============================================================


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()

    user_id = update.effective_user.id
    member = get_current_member(update)

    if str(user_id) not in load_user_languages():
        await show_language_selection(update, context)
        return MAIN_MENU

    language = get_user_language(user_id)

    if member:
        await update.message.reply_text(
            f"{REG_TEXT['welcome'][language]}\n\n"
            f"Welcome back, {member['full_name']}!",
            parse_mode="Markdown"
        )
        return await show_organizations(update, context)

    await update.message.reply_text(
        f"{tr(update, 'welcome')}\n\n"
        f"{tr(update, 'about')}\n\n"
        f"Let's create your account.\n\n"
        f"{tr(update, 'name')}",
        parse_mode="Markdown"
    )
    return NAME

# ============================================================
# NAME
# ============================================================


async def get_name(update, context):
    name = update.message.text.strip()

    if len(name) < 2:
        await update.message.reply_text(tr(update, "valid_name"))
        return NAME

    context.user_data["full_name"] = name

    language = get_user_language(update.effective_user.id)
    button = KeyboardButton(
        REG_TEXT["share_phone"][language],
        request_contact=True
    )
    keyboard = ReplyKeyboardMarkup(
        [[button]],
        resize_keyboard=True,
        one_time_keyboard=True
    )

    await update.message.reply_text(
        tr(update, "nice", name=name),
        reply_markup=keyboard
    )
    return PHONE

# ============================================================
# PHONE
# ============================================================


async def get_phone(update, context):
    member = get_current_member(update)

    if member:
        return await show_main_menu(update, context)

    telegram_id = update.effective_user.id
    name = context.user_data.get("full_name")

    if not name:
        await update.message.reply_text(
            f"{tr(update, 'account_missing')}\n\n"
            "Please type /start again."
        )
        return ConversationHandler.END

    if update.message.contact:
        phone = update.message.contact.phone_number
    else:
        phone = update.message.text.strip()

    if len(phone) < 10:
        await update.message.reply_text(tr(update, "invalid_phone"))
        return PHONE

    try:
        member_id = create_member(telegram_id, name, phone)
        context.user_data["member_id"] = member_id

        await update.message.reply_text(
            tr(update, "registered"),
            reply_markup=ReplyKeyboardRemove(),
            parse_mode="Markdown"
        )

        return await show_main_menu(update, context)

    except Exception as error:
        print(f"Registration error: {error}")
        await update.message.reply_text(
            tr(update, "registration_error")
        )
        return PHONE

# ============================================================
# ORGANIZATIONS
# ============================================================


async def show_organizations(update, context):
    member = get_current_member(update)

    if not member:
        await update.message.reply_text(tr(update, "account_missing"))
        return ConversationHandler.END

    organizations = get_member_organizations(member["id"])
    language = get_user_language(update.effective_user.id)

    if not organizations:
        await update.message.reply_text(
            f"{tr(update, 'my_orgs_title')}\n\n"
            f"{tr(update, 'no_orgs')}",
            reply_markup=localized_orgs_empty_keyboard(update),
            parse_mode="Markdown"
        )
        return MAIN_MENU

    buttons = [
        [f"🏢 {organization['name']}"]
        for organization in organizations
    ]
    buttons.append([REG_TEXT["main_menu"][language]])

    await update.message.reply_text(
        f"{tr(update, 'my_orgs_title')}\n\n"
        f"{tr(update, 'select_org')}",
        reply_markup=ReplyKeyboardMarkup(
            buttons,
            resize_keyboard=True
        ),
        parse_mode="Markdown"
    )
    return ORGANIZATION_SELECTION

# ============================================================
# MAIN MENU ACTION
# ============================================================


async def main_menu_action(update, context):
    choice = update.message.text.strip()
    language = get_user_language(update.effective_user.id)

    if choice == REG_TEXT["my_orgs"][language]:
        return await show_organizations(update, context)

    if choice == REG_TEXT["join_org"][language]:
        await update.message.reply_text(
            tr(update, "join_prompt"),
            parse_mode="Markdown"
        )
        return JOIN_CODE

    if choice == REG_TEXT["create_org"][language]:
        await update.message.reply_text(
            tr(update, "create_prompt"),
            parse_mode="Markdown"
        )
        return ORG_NAME

    if choice == REG_TEXT["main_menu"][language]:
        return await show_main_menu(update, context)

    await update.message.reply_text(tr(update, "choose_menu"))
    return MAIN_MENU

# ============================================================
# SELECT ORGANIZATION
# ============================================================

async def select_organization(
    update,
    context
):

    choice = update.message.text.strip()

    if match_choice(update, "main_menu", choice):

        return await show_main_menu(update, context)

    organization_name = choice.replace(
        "🏢 ",
        "",
        1
    )

    member = get_current_member(update)

    organizations = get_member_organizations(
        member["id"]
    )

    selected = None

    for organization in organizations:

        if organization["name"] == organization_name:

            selected = organization
            break

    if not selected:

        await update.message.reply_text(
            tr(update, "org_not_found")
        )

        return ORGANIZATION_SELECTION

    context.user_data[
        "organization_id"
    ] = selected["id"]

    return await show_organization_dashboard(
        update,
        context,
        selected
    )


# ============================================================
# ORGANIZATION DASHBOARD
# ============================================================

def org_dashboard_content(language, organization, admin):
    """Build the (text, keyboard) pair for an organization dashboard,
    independent of any `update` — shared by the normal flow and by
    the /language redraw."""
    if admin:

        keyboard = ReplyKeyboardMarkup(
            [
                [REG_TEXT["btn_create_contribution"][language]],
                [REG_TEXT["btn_members"][language]],
                [REG_TEXT["btn_contributions"][language]],
                [REG_TEXT["btn_reports"][language]],
                [REG_TEXT["btn_settings"][language]],
                [REG_TEXT["btn_switch_org"][language]]
            ],
            resize_keyboard=True
        )

        text = (
            f"🏢 *{organization['name']}*\n\n"
            f"{tr_lang(language, 'admin_role_label')}\n\n"
            f"{tr_lang(language, 'admin_dashboard_prompt')}"
        )

    else:

        keyboard = ReplyKeyboardMarkup(
            [
                [REG_TEXT["btn_my_contributions"][language]],
                [REG_TEXT["btn_outstanding"][language]],
                [REG_TEXT["btn_my_history"][language]],
                [REG_TEXT["btn_switch_org"][language]]
            ],
            resize_keyboard=True
        )

        text = (
            f"🏢 *{organization['name']}*\n\n"
            f"{tr_lang(language, 'member_role_label')}\n\n"
            f"{tr_lang(language, 'member_dashboard_prompt')}"
        )

    return text, keyboard


async def send_organization_dashboard_to_chat(bot, chat_id, language, organization, admin):
    """Redraw the organization dashboard for a chat we don't have a
    fresh `update` for — used when a user switches language via
    /language while already inside an organization."""
    text, keyboard = org_dashboard_content(language, organization, admin)
    await bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=keyboard,
        parse_mode="Markdown"
    )


async def show_organization_dashboard(
    update,
    context,
    organization=None
):

    member = get_current_member(update)
    language = get_user_language(update.effective_user.id)

    if not organization:

        organization = get_organization_by_id(
            context.user_data.get(
                "organization_id"
            )
        )

    if not organization:

        await update.message.reply_text(
            tr(update, "org_not_found")
        )

        return ConversationHandler.END

    admin = is_admin(
        member,
        organization
    )

    context.user_data[
        "is_admin"
    ] = admin

    context.user_data["current_screen"] = ("org_dashboard", organization["id"])

    text, keyboard = org_dashboard_content(language, organization, admin)

    await update.message.reply_text(
        text,
        reply_markup=keyboard,
        parse_mode="Markdown"
    )

    return ORG_MENU


# ============================================================
# ORGANIZATION SETTINGS
# ============================================================

def settings_menu_keyboard(language):
    return ReplyKeyboardMarkup(
        [
            [REG_TEXT["btn_rename_org"][language]],
            [REG_TEXT["btn_invite_code"][language]],
            [REG_TEXT["btn_manage_schemes"][language]],
            [REG_TEXT["btn_remove_member"][language]],
            [REG_TEXT["btn_delete_org"][language]],
            [REG_TEXT["btn_back_to_dashboard"][language]]
        ],
        resize_keyboard=True
    )


async def show_settings_menu(update, context, organization):
    language = get_user_language(update.effective_user.id)

    context.user_data["organization_id"] = organization["id"]
    context.user_data["current_screen"] = ("settings", organization["id"])

    await update.message.reply_text(
        tr(update, "settings_menu_title", org=organization["name"]),
        reply_markup=settings_menu_keyboard(language),
        parse_mode="Markdown"
    )

    return SETTINGS_MENU


async def settings_menu_action(update, context):
    choice = update.message.text.strip()

    organization_id = context.user_data.get("organization_id")
    member = get_current_member(update)
    organization = get_organization_by_id(organization_id)

    if not organization:
        await update.message.reply_text(tr(update, "org_not_found"))
        return ConversationHandler.END

    if not is_admin(member, organization):
        await update.message.reply_text(tr(update, "admin_only"))
        return ORG_MENU

    # --------------------------------------------------------
    # BACK TO DASHBOARD
    # --------------------------------------------------------

    if match_choice(update, "btn_back_to_dashboard", choice):

        return await show_organization_dashboard(
            update,
            context,
            organization
        )

    # --------------------------------------------------------
    # RENAME
    # --------------------------------------------------------

    if match_choice(update, "btn_rename_org", choice):

        await update.message.reply_text(
            tr(update, "rename_prompt"),
            reply_markup=ReplyKeyboardRemove(),
            parse_mode="Markdown"
        )

        return SETTINGS_RENAME

    # --------------------------------------------------------
    # INVITE CODE
    # --------------------------------------------------------

    if match_choice(update, "btn_invite_code", choice):

        language = get_user_language(update.effective_user.id)

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    tr(update, "btn_regenerate_code"),
                    callback_data=f"settings_regen:{organization['id']}"
                )
            ]
        ])

        await update.message.reply_text(
            tr(update, "invite_code_display", code=organization["invite_code"]),
            reply_markup=keyboard,
            parse_mode="Markdown"
        )

        return SETTINGS_MENU

    # --------------------------------------------------------
    # MANAGE SCHEMES
    # --------------------------------------------------------

    if match_choice(update, "btn_manage_schemes", choice):

        schemes = settings_get_schemes(organization_id)

        if not schemes:
            await update.message.reply_text(tr(update, "no_schemes"))
            return SETTINGS_MENU

        keyboard = []

        for scheme in schemes:
            status_label = tr(
                update,
                "scheme_active_label" if scheme["active"] else "scheme_inactive_label"
            )
            keyboard.append([
                InlineKeyboardButton(
                    f"{status_label} · {scheme['name']} (₦{scheme['amount']:,.2f})",
                    callback_data=f"scheme_toggle:{scheme['id']}"
                )
            ])

        await update.message.reply_text(
            tr(update, "schemes_manage_title", org=organization["name"]),
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )

        return SETTINGS_MENU

    # --------------------------------------------------------
    # REMOVE MEMBER
    # --------------------------------------------------------

    if match_choice(update, "btn_remove_member", choice):

        members = get_organization_members(organization_id)
        removable = [m for m in members if m["id"] != member["id"]]

        if not removable:
            await update.message.reply_text(tr(update, "no_removable_members"))
            return SETTINGS_MENU

        keyboard = [
            [
                InlineKeyboardButton(
                    f"👤 {m['full_name']}",
                    callback_data=f"remove_member:{m['id']}"
                )
            ]
            for m in removable
        ]

        await update.message.reply_text(
            tr(update, "remove_member_title", org=organization["name"]),
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )

        return SETTINGS_MENU

    # --------------------------------------------------------
    # DELETE ORGANIZATION
    # --------------------------------------------------------

    if match_choice(update, "btn_delete_org", choice):

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    tr(update, "btn_delete_confirm"),
                    callback_data=f"delete_org_confirm:{organization['id']}"
                ),
                InlineKeyboardButton(
                    tr(update, "btn_delete_cancel"),
                    callback_data="delete_org_cancel"
                )
            ]
        ])

        await update.message.reply_text(
            tr(update, "delete_org_confirm_prompt", org=organization["name"]),
            reply_markup=keyboard,
            parse_mode="Markdown"
        )

        return SETTINGS_MENU

    await update.message.reply_text(tr(update, "choose_menu"))

    return SETTINGS_MENU


async def get_org_rename(update, context):
    new_name = update.message.text.strip()

    if len(new_name) < 3:
        await update.message.reply_text(tr(update, "invalid_org_name"))
        return SETTINGS_RENAME

    organization_id = context.user_data.get("organization_id")
    member = get_current_member(update)
    organization = get_organization_by_id(organization_id)

    if not organization:
        await update.message.reply_text(tr(update, "org_not_found"))
        return ConversationHandler.END

    if not is_admin(member, organization):
        await update.message.reply_text(tr(update, "admin_only"))
        return ORG_MENU

    settings_rename_organization(organization_id, new_name)
    organization = get_organization_by_id(organization_id)

    await update.message.reply_text(
        tr(update, "org_renamed", name=new_name),
        parse_mode="Markdown"
    )

    return await show_settings_menu(update, context, organization)


async def settings_regen_callback(update, context):
    query = update.callback_query
    await query.answer()

    organization_id = int(query.data.split(":")[1])
    member = get_current_member(update)
    organization = get_organization_by_id(organization_id)
    language = get_user_language(update.effective_user.id)

    if not organization or not is_admin(member, organization):
        await query.message.reply_text(tr_lang(language, "admin_only"))
        return

    while True:
        new_code = "CH-" + secrets.token_hex(3).upper()
        if not get_organization_by_invite_code(new_code):
            break

    settings_update_invite_code(organization_id, new_code)

    await query.edit_message_text(
        tr_lang(language, "invite_code_regenerated", code=new_code),
        parse_mode="Markdown"
    )


async def scheme_toggle_callback(update, context):
    query = update.callback_query
    await query.answer()

    scheme_id = int(query.data.split(":")[1])
    member = get_current_member(update)
    language = get_user_language(update.effective_user.id)

    organization_id = context.user_data.get("organization_id")
    organization = get_organization_by_id(organization_id)

    if not organization or not is_admin(member, organization):
        await query.message.reply_text(tr_lang(language, "admin_only"))
        return

    new_active = settings_toggle_scheme(scheme_id, organization_id)

    if new_active is None:
        await query.message.reply_text(tr_lang(language, "org_not_found"))
        return

    schemes = settings_get_schemes(organization_id)
    toggled = next((s for s in schemes if s["id"] == scheme_id), None)
    scheme_name = toggled["name"] if toggled else ""

    key = "scheme_toggled_activated" if new_active else "scheme_toggled_deactivated"

    await query.message.reply_text(
        tr_lang(language, key, name=scheme_name),
        parse_mode="Markdown"
    )

    # Redraw the list so the status label reflects the change.
    keyboard = []
    for s in schemes:
        status_label = tr_lang(
            language,
            "scheme_active_label" if s["active"] else "scheme_inactive_label"
        )
        keyboard.append([
            InlineKeyboardButton(
                f"{status_label} · {s['name']} (₦{s['amount']:,.2f})",
                callback_data=f"scheme_toggle:{s['id']}"
            )
        ])

    try:
        await query.edit_message_reply_markup(
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
    except Exception:
        pass


async def remove_member_callback(update, context):
    query = update.callback_query
    await query.answer()

    target_member_id = int(query.data.split(":")[1])
    admin_member = get_current_member(update)
    language = get_user_language(update.effective_user.id)

    organization_id = context.user_data.get("organization_id")
    organization = get_organization_by_id(organization_id)

    if not organization or not is_admin(admin_member, organization):
        await query.message.reply_text(tr_lang(language, "admin_only"))
        return

    if target_member_id == admin_member["id"]:
        await query.message.reply_text(tr_lang(language, "cannot_remove_self"))
        return

    target = get_member_by_id(target_member_id)
    target_name = target["full_name"] if target else ""

    settings_remove_member(organization_id, target_member_id)

    await query.message.reply_text(
        tr_lang(language, "member_removed", name=target_name),
        parse_mode="Markdown"
    )


async def delete_org_callback(update, context):
    query = update.callback_query
    await query.answer()

    language = get_user_language(update.effective_user.id)

    if query.data == "delete_org_cancel":
        await query.edit_message_text(tr_lang(language, "delete_cancelled"))
        return

    organization_id = int(query.data.split(":")[1])
    member = get_current_member(update)
    organization = get_organization_by_id(organization_id)

    if not organization or not is_admin(member, organization):
        await query.message.reply_text(tr_lang(language, "admin_only"))
        return

    org_name = organization["name"]
    settings_delete_organization(organization_id)

    await query.edit_message_text(
        tr_lang(language, "org_deleted", org=org_name),
        parse_mode="Markdown"
    )

    context.user_data["organization_id"] = None
    context.user_data["current_screen"] = ("main_menu", None)

    await send_main_menu_to_chat(context.bot, update.effective_chat.id, language)


# ============================================================
# MEMBER MANAGEMENT HELPERS
# ============================================================

def get_member_stats(member_id, organization_id):
    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN co.status = 'paid' THEN 1 ELSE 0 END) AS paid,
            SUM(CASE WHEN co.status = 'missed' THEN 1 ELSE 0 END) AS missed,
            SUM(CASE WHEN co.status IN ('pending', 'payment_submitted')
                     THEN 1 ELSE 0 END) AS pending
        FROM contribution_obligations co
        INNER JOIN contribution_schemes cs
            ON co.scheme_id = cs.id
        WHERE co.member_id = ?
          AND cs.organization_id = ?
    """, (member_id, organization_id))

    row = cursor.fetchone()
    connection.close()

    total = row["total"] or 0
    paid = row["paid"] or 0
    missed = row["missed"] or 0
    pending = row["pending"] or 0
    rate = (paid / total * 100) if total else 0

    return total, paid, missed, pending, rate


def get_member_recent_obligations(member_id, organization_id):
    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT
            cs.name AS scheme_name,
            co.amount,
            co.due_date,
            co.status
        FROM contribution_obligations co
        INNER JOIN contribution_schemes cs
            ON co.scheme_id = cs.id
        WHERE co.member_id = ?
          AND cs.organization_id = ?
        ORDER BY co.due_date DESC
        LIMIT 10
    """, (member_id, organization_id))

    rows = cursor.fetchall()
    connection.close()
    return rows


async def show_member_profile(update, context):
    query = update.callback_query
    await query.answer()

    organization_id = context.user_data.get("organization_id")
    language = get_user_language(update.effective_user.id)

    try:
        member_id = int(query.data.split(":")[1])
    except (IndexError, ValueError):
        await query.edit_message_text(tr_lang(language, "invalid_member"))
        return

    if not organization_id:
        await query.edit_message_text(tr_lang(language, "org_not_found"))
        return

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT m.id, m.full_name, m.telegram_id
        FROM members m
        INNER JOIN organization_members om
            ON m.id = om.member_id
        WHERE m.id = ?
          AND om.organization_id = ?
        LIMIT 1
    """, (member_id, organization_id))

    member_item = cursor.fetchone()
    connection.close()

    if not member_item:
        await query.edit_message_text(tr_lang(language, "member_not_found"))
        return

    total, paid, missed, pending, rate = get_member_stats(
        member_id,
        organization_id
    )

    rows = get_member_recent_obligations(
        member_id,
        organization_id
    )

    language = get_user_language(update.effective_user.id)

    message = tr_lang(
        language,
        "member_profile_header",
        name=member_item["full_name"],
        total=total,
        paid=paid,
        pending=pending,
        missed=missed,
        rate=f"{rate:.1f}"
    )

    if rows:
        message += tr_lang(language, "recent_contributions_header")

        status_keys = {
            "paid": "status_paid",
            "missed": "status_missed",
            "payment_submitted": "status_submitted",
        }

        for row in rows:
            label = tr_lang(
                language,
                status_keys.get(row["status"], "status_pending")
            )

            message += (
                f"{row['scheme_name']} — "
                f"₦{row['amount']:,.2f}\n"
                f"   {row['due_date']} · {label}\n"
            )
    else:
        message += tr_lang(language, "no_contribution_records")

    await query.edit_message_text(
        message,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(
                tr_lang(language, "back_to_members"),
                callback_data="members_back"
            )]
        ])
    )


async def member_management_callback(update, context):
    query = update.callback_query

    if query.data.startswith("member:"):
        await show_member_profile(update, context)
        return

    if query.data == "members_back":
        await query.answer()

        organization_id = context.user_data.get("organization_id")
        organization = get_organization_by_id(organization_id)
        language = get_user_language(update.effective_user.id)

        if not organization:
            await query.edit_message_text(tr_lang(language, "org_not_found"))
            return

        await query.edit_message_text(
            tr_lang(language, "members_title", org=organization["name"]),
            parse_mode="Markdown"
        )

        return

# ============================================================
# ORGANIZATION MENU
# ============================================================

async def organization_menu_action(
    update,
    context
):

    choice = update.message.text.strip()

    organization_id = context.user_data.get(
        "organization_id"
    )

    member = get_current_member(update)

    organization = get_organization_by_id(
        organization_id
    )

    language = get_user_language(update.effective_user.id)

    # --------------------------------------------------------
    # SWITCH
    # --------------------------------------------------------

    if match_choice(update, "btn_switch_org", choice):

        return await show_organizations(
            update,
            context
        )

    if not organization:
        await update.message.reply_text(tr(update, "org_not_found"))
        return ConversationHandler.END

    # ========================================================
    # ADMIN — CREATE CONTRIBUTION
    # ========================================================

    if match_choice(update, "btn_create_contribution", choice):

        if not is_admin(
            member,
            organization
        ):

            await update.message.reply_text(
                tr(update, "admin_only")
            )

            return ORG_MENU

        await update.message.reply_text(
            tr(update, "create_contribution_prompt"),
            parse_mode="Markdown"
        )

        return SCHEME_NAME

    # ========================================================
    # ADMIN — MEMBERS
    # ========================================================

    if match_choice(update, "btn_members", choice):

        members = get_organization_members(
            organization_id
        )

        if not members:
            await update.message.reply_text(
                f"{tr(update, 'members_title', org=organization['name'])}\n\n"
                f"{tr(update, 'no_members')}",
                parse_mode="Markdown"
            )
            return ORG_MENU

        keyboard = []

        for member_item in members:
            total, paid, missed, pending, rate = get_member_stats(
                member_item["id"],
                organization_id
            )

            if total == 0:
                icon = "⚪"
            elif missed > 0:
                icon = "🔴"
            elif pending > 0:
                icon = "🟡"
            else:
                icon = "🟢"

            keyboard.append([
                InlineKeyboardButton(
                    f"{icon} {member_item['full_name']}",
                    callback_data=f"member:{member_item['id']}"
                )
            ])

        await update.message.reply_text(
            f"{tr(update, 'members_title', org=organization['name'])}\n\n"
            f"{tr(update, 'members_summary', count=len(members))}",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

        return ORG_MENU

    # ========================================================
    # ADMIN — CONTRIBUTIONS
    # ========================================================

    if match_choice(update, "btn_contributions", choice):

        submissions = get_pending_payment_submissions(
            organization_id
        )

        if not submissions:

            await update.message.reply_text(
                tr(update, "payment_submissions_title"),
                parse_mode="Markdown"
            )

            return ORG_MENU

        for submission in submissions:

            keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        tr(update, "btn_confirm"),
                        callback_data=(
                            f"confirm:{submission['id']}"
                        )
                    ),
                    InlineKeyboardButton(
                        tr(update, "btn_reject"),
                        callback_data=(
                            f"reject:{submission['id']}"
                        )
                    )
                ]
            ])

            await update.message.reply_text(
                tr(
                    update,
                    "submission_detail",
                    name=submission["full_name"],
                    scheme=submission["scheme_name"],
                    amount=f"{submission['amount']:,.2f}",
                    due_date=submission["due_date"],
                    method=submission["payment_method"],
                    reference=submission["payment_reference"]
                ),
                reply_markup=keyboard,
                parse_mode="Markdown"
            )

        return ORG_MENU

    # ========================================================
    # ADMIN — REPORTS
    # ========================================================

    if match_choice(update, "btn_reports", choice):

        await update.message.reply_text(
            tr(update, "reports_placeholder"),
            parse_mode="Markdown"
        )

        return ORG_MENU

    # ========================================================
    # ADMIN — SETTINGS
    # ========================================================

    if match_choice(update, "btn_settings", choice):

        if not is_admin(
            member,
            organization
        ):

            await update.message.reply_text(
                tr(update, "admin_only")
            )

            return ORG_MENU

        return await show_settings_menu(
            update,
            context,
            organization
        )

    # ========================================================
    # MEMBER — OUTSTANDING
    # ========================================================

    if match_choice(update, "btn_outstanding", choice):

        return await show_member_obligations(
            update,
            context,
            only_outstanding=True
        )

    # ========================================================
    # MEMBER — MY CONTRIBUTIONS
    # ========================================================

    if match_choice(update, "btn_my_contributions", choice):

        return await show_member_obligations(
            update,
            context,
            only_outstanding=False
        )

    # ========================================================
    # MEMBER — HISTORY
    # ========================================================

    if match_choice(update, "btn_my_history", choice):

        contributions = get_member_contributions(
            member["id"]
        )

        if not contributions:

            await update.message.reply_text(
                tr(update, "no_contribution_records")
            )

            return ORG_MENU

        message = ""

        status_label = tr(update, "status_paid")

        for contribution in contributions:

            message += (
                f"{status_label} {contribution['scheme_name']}\n"
                f"₦{contribution['amount']:,.2f}\n"
                f"{contribution['contribution_date']}\n\n"
            )

        await update.message.reply_text(
            message,
            parse_mode="Markdown"
        )

        return ORG_MENU

    await update.message.reply_text(
        tr(update, "choose_menu")
    )

    return ORG_MENU


# ============================================================
# SHOW MEMBER OBLIGATIONS
# ============================================================

async def show_member_obligations(
    update,
    context,
    only_outstanding=False
):

    member = get_current_member(update)

    organization_id = context.user_data.get(
        "organization_id"
    )

    if only_outstanding:

        obligations = get_member_obligations(
            member["id"],
            organization_id,
            status="pending"
        )

    else:

        obligations = get_member_obligations(
            member["id"],
            organization_id
        )

    if not obligations:

        await update.message.reply_text(
            tr(update, "no_obligations")
        )

        return ORG_MENU

    status_keys = {
        "pending": "status_pending",
        "payment_submitted": "status_payment_submitted_full",
        "paid": "status_paid",
        "missed": "status_missed"
    }

    for obligation in obligations:

        status = tr(
            update,
            status_keys.get(obligation["status"], "status_pending")
        )

        message = tr(
            update,
            "obligation_card",
            scheme=obligation["scheme_name"],
            amount=f"{obligation['amount']:,.2f}",
            due_date=obligation["due_date"],
            status=status
        )

        keyboard = None

        if obligation["status"] == "pending":

            keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        tr(update, "btn_i_paid"),
                        callback_data=(
                            f"pay:{obligation['id']}"
                        )
                    )
                ]
            ])

        await update.message.reply_text(
            message,
            reply_markup=keyboard,
            parse_mode="Markdown"
        )

    return ORG_MENU


# ============================================================
# PAYMENT BUTTON
# ============================================================

async def payment_button(
    update,
    context
):

    query = update.callback_query

    await query.answer()

    data = query.data

    if not data.startswith("pay:"):

        return

    obligation_id = int(
        data.split(":")[1]
    )

    obligation = get_obligation_by_id(
        obligation_id
    )

    if not obligation:

        await query.message.reply_text(
            tr(update, "obligation_not_found")
        )

        return

    member = get_current_member(
        update
    )

    if obligation["member_id"] != member["id"]:

        await query.message.reply_text(
            tr(update, "not_your_obligation")
        )

        return

    context.user_data[
        "payment_obligation_id"
    ] = obligation_id

    language = get_user_language(update.effective_user.id)

    keyboard = ReplyKeyboardMarkup(
        [
            [REG_TEXT["pay_cash"][language]],
            [REG_TEXT["pay_bank"][language]],
            [REG_TEXT["pay_other"][language]]
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )

    await query.message.reply_text(
        tr(update, "payment_method_question"),
        reply_markup=keyboard,
        parse_mode="Markdown"
    )


# ============================================================
# PAYMENT METHOD
# ============================================================

async def get_payment_method(
    update,
    context
):

    method = update.message.text.strip()
    language = get_user_language(update.effective_user.id)

    valid_methods = [
        REG_TEXT["pay_cash"][language],
        REG_TEXT["pay_bank"][language],
        REG_TEXT["pay_other"][language]
    ]

    if method not in valid_methods:

        await update.message.reply_text(
            tr(update, "invalid_payment_method")
        )

        return PAYMENT_METHOD

    context.user_data[
        "payment_method"
    ] = method

    await update.message.reply_text(
        tr(update, "payment_reference_prompt"),
        parse_mode="Markdown"
    )

    return PAYMENT_REFERENCE


# ============================================================
# PAYMENT REFERENCE
# ============================================================

async def get_payment_reference(
    update,
    context
):

    reference = update.message.text.strip()

    obligation_id = context.user_data.get(
        "payment_obligation_id"
    )

    method = context.user_data.get(
        "payment_method"
    )

    if not obligation_id or not method:

        await update.message.reply_text(
            tr(update, "payment_flow_error")
        )

        return ORG_MENU

    updated = submit_payment(
        obligation_id,
        method,
        reference
    )

    if not updated:

        await update.message.reply_text(
            tr(update, "payment_already_submitted")
        )

        return ORG_MENU

    await update.message.reply_text(
        tr(update, "payment_submitted_success"),
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="Markdown"
    )

    context.user_data.pop(
        "payment_obligation_id",
        None
    )

    context.user_data.pop(
        "payment_method",
        None
    )

    return ORG_MENU


# ============================================================
# CREATE ORGANIZATION
# ============================================================


async def create_new_organization(update, context):
    name = update.message.text.strip()

    if len(name) < 3:
        await update.message.reply_text(
            tr(update, "invalid_org_name")
        )
        return ORG_NAME

    member = get_current_member(update)

    while True:
        invite_code = "CH-" + secrets.token_hex(3).upper()
        if not get_organization_by_invite_code(invite_code):
            break

    try:
        organization_id = create_organization(
            name,
            invite_code,
            member["id"]
        )

        add_member_to_organization(
            organization_id,
            member["id"]
        )

        organization = get_organization_by_id(organization_id)
        context.user_data["organization_id"] = organization_id

        await update.message.reply_text(
            tr(update, "created", name=name, code=invite_code),
            reply_markup=ReplyKeyboardRemove(),
            parse_mode="Markdown"
        )

        return await show_organization_dashboard(
            update,
            context,
            organization
        )

    except Exception as error:
        print(f"Create organization error: {error}")
        await update.message.reply_text(
            tr(update, "create_error")
        )
        return ORG_NAME

# ============================================================
# JOIN ORGANIZATION
# ============================================================


async def join_organization(update, context):
    code = update.message.text.strip().upper()

    organization = get_organization_by_invite_code(code)

    if not organization:
        await update.message.reply_text(
            tr(update, "invalid_code")
        )
        return JOIN_CODE

    member = get_current_member(update)

    add_member_to_organization(
        organization["id"],
        member["id"]
    )

    schemes = get_contribution_schemes(
        organization["id"]
    )

    for scheme in schemes:
        create_obligations_for_scheme_for_member(
            scheme["id"],
            member["id"]
        )

    context.user_data["organization_id"] = organization["id"]

    await update.message.reply_text(
        tr(update, "joined", name=organization["name"]),
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="Markdown"
    )

    return await show_organization_dashboard(
        update,
        context,
        organization
    )

# ============================================================
# CREATE CONTRIBUTION — NAME
# ============================================================

async def get_scheme_name(
    update,
    context
):

    name = update.message.text.strip()

    if len(name) < 2:

        await update.message.reply_text(
            tr(update, "invalid_scheme_name")
        )

        return SCHEME_NAME

    context.user_data[
        "scheme_name"
    ] = name

    await update.message.reply_text(
        tr(update, "scheme_amount_prompt"),
        parse_mode="Markdown"
    )

    return SCHEME_AMOUNT


# ============================================================
# CREATE CONTRIBUTION — AMOUNT
# ============================================================

async def get_scheme_amount(
    update,
    context
):

    try:

        amount = float(
            update.message.text
            .replace(",", "")
            .strip()
        )

        if amount <= 0:
            raise ValueError

    except ValueError:

        await update.message.reply_text(
            tr(update, "invalid_amount")
        )

        return SCHEME_AMOUNT

    context.user_data[
        "scheme_amount"
    ] = amount

    language = get_user_language(update.effective_user.id)

    keyboard = ReplyKeyboardMarkup(
        [
            [REG_TEXT["freq_weekly"][language]],
            [REG_TEXT["freq_monthly"][language]],
            [REG_TEXT["freq_onetime"][language]]
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )

    await update.message.reply_text(
        tr(update, "scheme_frequency_prompt", amount=f"{amount:,.2f}"),
        reply_markup=keyboard
    )

    return SCHEME_FREQUENCY


# ============================================================
# FREQUENCY
# ============================================================

async def get_scheme_frequency(
    update,
    context
):

    choice = update.message.text.strip()
    language = get_user_language(update.effective_user.id)

    frequencies = {
        REG_TEXT["freq_weekly"][language]: "weekly",
        REG_TEXT["freq_monthly"][language]: "monthly",
        REG_TEXT["freq_onetime"][language]: "one-time"
    }

    if choice not in frequencies:

        await update.message.reply_text(
            tr(update, "invalid_frequency")
        )

        return SCHEME_FREQUENCY

    frequency = frequencies[choice]

    context.user_data[
        "scheme_frequency"
    ] = frequency

    if frequency == "weekly":

        keyboard = weekday_keyboard(language)

        await update.message.reply_text(
            tr(update, "weekly_due_prompt"),
            reply_markup=keyboard
        )

        return SCHEME_DUE_DAY

    if frequency == "monthly":

        await update.message.reply_text(
            tr(update, "monthly_due_prompt"),
            parse_mode="Markdown"
        )

        return SCHEME_DUE_DAY

    context.user_data[
        "scheme_due_day"
    ] = "one-time"

    return await save_contribution_scheme(
        update,
        context
    )


# ============================================================
# DUE DAY
# ============================================================

async def get_scheme_due_day(
    update,
    context
):

    value = update.message.text.strip()
    language = get_user_language(update.effective_user.id)

    frequency = context.user_data.get(
        "scheme_frequency"
    )

    if frequency == "weekly":

        canonical_day = weekday_label_to_en(language, value)

        if canonical_day is None:

            await update.message.reply_text(
                tr(update, "invalid_day")
            )

            return SCHEME_DUE_DAY

        # Store the canonical English day name regardless of the
        # admin's display language, so it's consistent in the database.
        value = canonical_day

    elif frequency == "monthly":

        try:

            day = int(value)

            if day < 1 or day > 31:
                raise ValueError

            value = str(day)

        except ValueError:

            await update.message.reply_text(
                tr(update, "invalid_month_day")
            )

            return SCHEME_DUE_DAY

    context.user_data[
        "scheme_due_day"
    ] = value

    return await save_contribution_scheme(
        update,
        context
    )


# ============================================================
# SAVE CONTRIBUTION SCHEME
# ============================================================

async def save_contribution_scheme(
    update,
    context
):

    member = get_current_member(update)

    organization_id = context.user_data.get(
        "organization_id"
    )

    organization = get_organization_by_id(
        organization_id
    )

    if not organization:

        await update.message.reply_text(
            tr(update, "org_not_found")
        )

        return ConversationHandler.END

    if not is_admin(
        member,
        organization
    ):

        await update.message.reply_text(
            tr(update, "admin_only")
        )

        return ORG_MENU

    name = context.user_data[
        "scheme_name"
    ]

    amount = context.user_data[
        "scheme_amount"
    ]

    frequency = context.user_data[
        "scheme_frequency"
    ]

    due_day = context.user_data[
        "scheme_due_day"
    ]

    try:

        scheme_id = create_contribution_scheme(
            organization_id,
            name,
            amount,
            frequency,
            due_day
        )

        # VERY IMPORTANT:
        # Create an obligation for every current member.
        number_created = (
            create_obligations_for_scheme(
                scheme_id
            )
        )

        language = get_user_language(update.effective_user.id)

        frequency_label = {
            "weekly": REG_TEXT["freq_weekly"],
            "monthly": REG_TEXT["freq_monthly"],
            "one-time": REG_TEXT["freq_onetime"],
        }.get(frequency, {}).get(language, frequency.title())

        due_day_display = (
            weekday_en_to_label(language, due_day)
            if frequency == "weekly" else due_day
        )

        await update.message.reply_text(
            tr(
                update,
                "scheme_created",
                name=name,
                amount=f"{amount:,.2f}",
                frequency=frequency_label,
                due_day=due_day_display,
                count=number_created
            ),
            reply_markup=ReplyKeyboardRemove(),
            parse_mode="Markdown"
        )

        context.user_data.pop(
            "scheme_name",
            None
        )

        context.user_data.pop(
            "scheme_amount",
            None
        )

        context.user_data.pop(
            "scheme_frequency",
            None
        )

        context.user_data.pop(
            "scheme_due_day",
            None
        )

        return await show_organization_dashboard(
            update,
            context,
            organization
        )

    except Exception as error:

        print(
            f"Save contribution error: {error}"
        )

        await update.message.reply_text(
            tr(update, "scheme_save_error")
        )

        return ORG_MENU


# ============================================================
# PAYMENT CONFIRM / REJECT
# ============================================================

async def payment_admin_action(
    update,
    context
):

    query = update.callback_query

    await query.answer()

    action, obligation_id = (
        query.data.split(":")
    )

    obligation_id = int(
        obligation_id
    )

    obligation = get_obligation_by_id(
        obligation_id
    )

    if not obligation:

        await query.message.reply_text(
            tr(update, "payment_record_not_found")
        )

        return

    admin = get_current_member(
        update
    )

    organization = get_organization_by_id(
        obligation["organization_id"]
    )

    if not is_admin(
        admin,
        organization
    ):

        await query.message.reply_text(
            tr(update, "verify_admin_only")
        )

        return

    admin_language = get_user_language(update.effective_user.id)
    member_language = get_user_language(obligation["telegram_id"])

    if action == "confirm":

        updated = confirm_payment(
            obligation_id
        )

        if updated:

            await query.message.edit_text(
                tr_lang(
                    admin_language,
                    "payment_confirmed_admin",
                    name=obligation["full_name"],
                    scheme=obligation["scheme_name"],
                    amount=f"{obligation['amount']:,.2f}"
                ),
                parse_mode="Markdown"
            )

            # Notify member
            try:

                await context.bot.send_message(
                    chat_id=obligation["telegram_id"],
                    text=tr_lang(
                        member_language,
                        "payment_confirmed_member",
                        amount=f"{obligation['amount']:,.2f}",
                        scheme=obligation["scheme_name"]
                    ),
                    parse_mode="Markdown"
                )

            except Exception as error:

                print(
                    f"Notification error: {error}"
                )

        else:

            await query.message.reply_text(
                tr_lang(admin_language, "payment_already_processed")
            )

    elif action == "reject":

        updated = reject_payment(
            obligation_id
        )

        if updated:

            await query.message.edit_text(
                tr_lang(
                    admin_language,
                    "payment_rejected_admin",
                    name=obligation["full_name"],
                    scheme=obligation["scheme_name"]
                ),
                parse_mode="Markdown"
            )

            try:

                await context.bot.send_message(
                    chat_id=obligation["telegram_id"],
                    text=tr_lang(
                        member_language,
                        "payment_rejected_member",
                        scheme=obligation["scheme_name"]
                    ),
                    parse_mode="Markdown"
                )

            except Exception as error:

                print(
                    f"Notification error: {error}"
                )

        else:

            await query.message.reply_text(
                tr_lang(admin_language, "payment_already_processed")
            )


# ============================================================
# AUTOMATIC CONTRIBUTION REMINDER SYSTEM
# ============================================================

from datetime import date, timedelta
from zoneinfo import ZoneInfo


LAGOS_TIMEZONE = ZoneInfo(
    "Africa/Lagos"
)


async def contribution_scheduler(
    context: ContextTypes.DEFAULT_TYPE
):

    print(
        "🔄 Running ContribHub automatic scheduler..."
    )

    try:

        # ----------------------------------------------------
        # 1. Create future obligations
        # ----------------------------------------------------

        created = ensure_future_obligations()

        if created:

            print(
                f"✅ Created {created} new obligation(s)."
            )

        # ----------------------------------------------------
        # 2. Mark old pending obligations as missed
        # ----------------------------------------------------

        missed = mark_due_obligations_as_missed()

        if missed:

            print(
                f"🔴 Marked {missed} obligation(s) as missed."
            )

        # ----------------------------------------------------
        # 3. Remind people whose contributions
        #    are due today
        # ----------------------------------------------------

        today = date.today()

        today_obligations = (
            get_obligations_due_on(
                today
            )
        )

        for obligation in today_obligations:

            try:

                member_language = get_user_language(obligation["telegram_id"])

                await context.bot.send_message(

                    chat_id=obligation[
                        "telegram_id"
                    ],

                    text=tr_lang(
                        member_language,
                        "reminder_due_today",
                        scheme=obligation["scheme_name"],
                        amount=f"{obligation['amount']:,.2f}"
                    ),

                    parse_mode="Markdown"
                )

            except Exception as error:

                print(
                    "Could not send today's reminder "
                    f"to {obligation['telegram_id']}: "
                    f"{error}"
                )

        # ----------------------------------------------------
        # 4. Remind people one day before payment
        # ----------------------------------------------------

        tomorrow = (
            today +
            timedelta(days=1)
        )

        tomorrow_obligations = (
            get_obligations_due_on(
                tomorrow
            )
        )

        for obligation in tomorrow_obligations:

            try:

                member_language = get_user_language(obligation["telegram_id"])

                await context.bot.send_message(

                    chat_id=obligation[
                        "telegram_id"
                    ],

                    text=tr_lang(
                        member_language,
                        "reminder_due_tomorrow",
                        scheme=obligation["scheme_name"],
                        amount=f"{obligation['amount']:,.2f}"
                    ),

                    parse_mode="Markdown"
                )

            except Exception as error:

                print(
                    "Could not send reminder "
                    f"to {obligation['telegram_id']}: "
                    f"{error}"
                )

        # ----------------------------------------------------
        # 5. Notify members about missed payments
        # ----------------------------------------------------

        missed_obligations = (
            get_missed_obligations()
        )

        for obligation in missed_obligations:

            # We only want to notify for obligations
            # that were just missed.
            if obligation["due_date"] != (
                today -
                timedelta(days=1)
            ).isoformat():

                continue

            try:

                member_language = get_user_language(obligation["telegram_id"])

                await context.bot.send_message(

                    chat_id=obligation[
                        "telegram_id"
                    ],

                    text=tr_lang(
                        member_language,
                        "reminder_missed",
                        scheme=obligation["scheme_name"],
                        amount=f"{obligation['amount']:,.2f}",
                        due_date=obligation["due_date"]
                    ),

                    parse_mode="Markdown"
                )

            except Exception as error:

                print(
                    "Could not send missed notification "
                    f"to {obligation['telegram_id']}: "
                    f"{error}"
                )

        print(
            "✅ Scheduler completed successfully."
        )

    except Exception as error:

        print(
            f"❌ Scheduler error: {error}"
        )

# ============================================================
# CANCEL
# ============================================================

async def cancel(
    update,
    context
):

    context.user_data.clear()

    await update.message.reply_text(
        tr(update, "action_cancelled"),
        reply_markup=ReplyKeyboardRemove()
    )

    return ConversationHandler.END


# ============================================================
# MAIN
# ============================================================

def main():

    initialize_database()

    migrate_database()

    application = (
        Application
        .builder()
        .token(BOT_TOKEN)
        .build()
    )

    # --------------------------------------------------------
    # MAIN CONVERSATION
    # --------------------------------------------------------

    conversation = ConversationHandler(

        entry_points=[
            CommandHandler(
                "start",
                start
            )
        ],

        states={

            NAME: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    get_name
                )
            ],

            PHONE: [
                MessageHandler(
                    filters.CONTACT |
                    (
                        filters.TEXT &
                        ~filters.COMMAND
                    ),
                    get_phone
                )
            ],

            MAIN_MENU: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    main_menu_action
                )
            ],

            JOIN_CODE: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    join_organization
                )
            ],

            ORG_NAME: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    create_new_organization
                )
            ],

            ORGANIZATION_SELECTION: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    select_organization
                )
            ],

            ORG_MENU: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    organization_menu_action
                )
            ],

            SCHEME_NAME: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    get_scheme_name
                )
            ],

            SCHEME_AMOUNT: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    get_scheme_amount
                )
            ],

            SCHEME_FREQUENCY: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    get_scheme_frequency
                )
            ],

            SCHEME_DUE_DAY: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    get_scheme_due_day
                )
            ],

            PAYMENT_METHOD: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    get_payment_method
                )
            ],

            PAYMENT_REFERENCE: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    get_payment_reference
                )
            ],

            SETTINGS_MENU: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    settings_menu_action
                )
            ],

            SETTINGS_RENAME: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    get_org_rename
                )
            ]
        },

        fallbacks=[
            CommandHandler(
                "cancel",
                cancel
            )
        ],

        allow_reentry=True
    )

    application.add_handler(
        conversation
    )


    application.add_handler(
        CommandHandler(
            "language",
            language_command
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            language_callback,
            pattern=r"^language:(en|yo|ig|ha)$"
        )
    )


    # --------------------------------------------------------
    # MEMBER MANAGEMENT
    # --------------------------------------------------------

    application.add_handler(
        CallbackQueryHandler(
            member_management_callback,
            pattern=r"^(member:|members_back)"
        )
    )

    # --------------------------------------------------------
    # MEMBER PAYMENT BUTTON
    # --------------------------------------------------------

    application.add_handler(
        CallbackQueryHandler(
            payment_button,
            pattern=r"^pay:"
        )
    )

    # --------------------------------------------------------
    # ADMIN PAYMENT ACTION
    # --------------------------------------------------------

    application.add_handler(
        CallbackQueryHandler(
            payment_admin_action,
            pattern=r"^(confirm|reject):"
        )
    )

    # --------------------------------------------------------
    # ORGANIZATION SETTINGS
    # --------------------------------------------------------

    application.add_handler(
        CallbackQueryHandler(
            settings_regen_callback,
            pattern=r"^settings_regen:"
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            scheme_toggle_callback,
            pattern=r"^scheme_toggle:"
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            remove_member_callback,
            pattern=r"^remove_member:"
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            delete_org_callback,
            pattern=r"^(delete_org_confirm:|delete_org_cancel)"
        )
    )

    print("====================================")
    print("       CONTRIBHUB BOT IS RUNNING")
    print("====================================")

    # --------------------------------------------------------
    # AUTOMATIC CONTRIBUTION SCHEDULER
    # --------------------------------------------------------

    application.job_queue.run_daily(
        contribution_scheduler,
        time=datetime.time(
            hour=8,
            minute=0,
            tzinfo=LAGOS_TIMEZONE
        ),
        name="contribution_scheduler"
    )

    application.run_polling()


# ============================================================
# START APPLICATION
# ============================================================

if __name__ == "__main__":
    main()
