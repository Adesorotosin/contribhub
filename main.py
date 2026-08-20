import datetime
import json

import secrets
from pathlib import Path
from urllib.parse import quote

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
    ORG_DESCRIPTION,
    ORGANIZATION_SELECTION,
    ORG_MENU,

    SCHEME_NAME,
    SCHEME_AMOUNT,
    SCHEME_FREQUENCY,
    SCHEME_DUE_DAY,

    PAYMENT_METHOD,
    PAYMENT_REFERENCE
) = range(14)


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


async def get_invite_link(context, invite_code):
    bot = await context.bot.get_me()
    return f"https://t.me/{bot.username}?start=org_{invite_code}"


def get_invite_share_url(invite_link, organization_name):
    text = f"Join {organization_name} on ContribHub"
    return (
        "https://t.me/share/url?url="
        f"{quote(invite_link, safe='')}"
        "&text="
        f"{quote(text, safe='')}"
    )


def get_invite_code_from_start(context):
    args = getattr(context, "args", None) or []
    if not args:
        return None

    payload = args[0].strip()
    if not payload.startswith("org_"):
        return None

    code = payload[4:].strip().upper()
    if not code or len(code) > 64:
        return None

    return code


async def prompt_invite_join(update, context, organization):
    language = get_user_language(update.effective_user.id)
    invite_link = await get_invite_link(context, organization["invite_code"])

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                REG_TEXT["invite_join_yes"][language],
                callback_data=f"orgjoin:{organization['id']}"
            )
        ],
        [
            InlineKeyboardButton(
                REG_TEXT["invite_join_no"][language],
                callback_data="orgjoin_cancel"
            )
        ]
    ])

    description = organization["description"] if "description" in organization.keys() else ""
    description_text = f"\n\n📝 *About:*\n{description}" if description else ""

    await update.effective_message.reply_text(
        f"{REG_TEXT['invite_join_title'][language]}\n\n"
        f"{REG_TEXT['invite_join_prompt'][language].format(name=organization['name'])}"
        f"{description_text}",
        reply_markup=keyboard,
        parse_mode="Markdown"
    )

    return ORG_MENU


async def complete_organization_join(update, context, organization):
    member = get_current_member(update)

    if not member:
        return ConversationHandler.END

    add_member_to_organization(
        organization["id"],
        member["id"]
    )

    schemes = get_contribution_schemes(organization["id"])

    for scheme in schemes:
        create_obligations_for_scheme_for_member(
            scheme["id"],
            member["id"]
        )

    context.user_data["organization_id"] = organization["id"]
    context.user_data.pop("pending_invite_code", None)

    language = get_user_language(update.effective_user.id)

    await update.effective_message.reply_text(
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
# MAIN MENU
# ============================================================


async def show_main_menu(update):
    await update.message.reply_text(
        tr(update, "main_menu_title"),
        reply_markup=localized_main_keyboard(update),
        parse_mode="Markdown"
    )
    return MAIN_MENU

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
    "invite_link_title": {
        "en": "🔗 *Organization Invite Link*",
        "yo": "🔗 *Ìjápọ̀ ìkésí ẹgbẹ*",
        "ig": "🔗 *Njikọ ịkpọ òkù nke otu*",
        "ha": "🔗 *Hanyar gayyatar ƙungiya*",
    },
    "invite_link_share": {
        "en": "📤 Share Invite Link",
        "yo": "📤 Pin ìjápọ̀ ìkésí",
        "ig": "📤 Kekọrịta njikọ ịkpọ òkù",
        "ha": "📤 Raba hanyar gayyata",
    },
    "invite_link_created": {
        "en": "Send this link to people you want to join your organization.",
        "yo": "Fi ìjápọ̀ yii ranṣẹ si awọn eniyan ti o fẹ ki wọn darapọ mọ ẹgbẹ rẹ.",
        "ig": "Ziga njikọ a nye ndị ị chọrọ ka ha sonyere otu gị.",
        "ha": "Aika wannan hanyar zuwa mutanen da kake son su shiga ƙungiyarka.",
    },
    "invite_join_title": {
        "en": "🔗 *Organization Invitation*",
        "yo": "🔗 *Ìkésí sí ẹgbẹ*",
        "ig": "🔗 *Ọkpụkpọ òkù ịbanye n'otu*",
        "ha": "🔗 *Gayyatar shiga ƙungiya*",
    },
    "invite_join_prompt": {
        "en": "You've been invited to join *{name}*. Would you like to join?",
        "yo": "A ti pe ọ lati darapọ mọ *{name}*. Ṣe o fẹ darapọ?",
        "ig": "A kpọrọ gị ka ị sonyere *{name}*. Ị chọrọ isonye?",
        "ha": "An gayyace ka ka shiga *{name}*. Kana son shiga?",
    },
    "invite_join_yes": {
        "en": "✅ Join Organization",
        "yo": "✅ Darapọ mọ ẹgbẹ",
        "ig": "✅ Sonyere otu",
        "ha": "✅ Shiga ƙungiya",
    },
    "invite_join_no": {
        "en": "❌ Not Now",
        "yo": "❌ Kii fun bayi",
        "ig": "❌ Ọ bụghị ugbu a",
        "ha": "❌ Ba yanzu ba",
    },
    "invite_cancelled": {
        "en": "No problem. You can join later using the invite link or code.",
        "yo": "Ko si wahala. O le darapọ mọ nigbamii nipa lilo ìjápọ̀ tabi koodu ìkésí.",
        "ig": "Ọ dịghị nsogbu. Ị nwere ike isonye ma emechaa site na njikọ ma ọ bụ koodu ịkpọ òkù.",
        "ha": "Babu matsala. Za ka iya shiga daga baya ta hanyar amfani da hanyar ko lambar gayyata.",
    },
    "invite_invalid": {
        "en": "❌ This organization invite link is invalid or no longer available.",
        "yo": "❌ Ìjápọ̀ ìkésí ẹgbẹ yii ko tọ tabi ko si mọ.",
        "ig": "❌ Njikọ ịkpọ òkù a ezighi ezi ma ọ bụ ọ naghịzi arụ ọrụ.",
        "ha": "❌ Wannan hanyar gayyatar ƙungiya ba daidai ba ce ko kuma ba ta samuwa.",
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
    "org_description_prompt": {
        "en": "📝 *Tell people about your organization.*\n\nWrite a short description (up to 500 characters). This will be shown to people before they join.\n\nYou can type `Skip` if you don't want to add one now.",
        "yo": "📝 *Sọ diẹ nipa ẹgbẹ rẹ.*\n\nKọ apejuwe kukuru (to awọn lẹta 500). A o fi han awọn eniyan ṣaaju ki wọn darapọ.\n\nO le tẹ `Skip` ti o ko ba fẹ fi ọkan kun bayi.",
        "ig": "📝 *Kọwa ntakịrị gbasara otu gị.*\n\nDee nkọwa dị mkpirikpi (ihe ruru mkpụrụedemede 500). A ga-egosi ya ndị mmadụ tupu ha sonyere.\n\nỊ nwere ike ide `Skip` ma ọ bụrụ na ị chọghị itinye ya ugbu a.",
        "ha": "📝 *Faɗa mana kaɗan game da ƙungiyarka.*\n\nRubuta taƙaitaccen bayani (har zuwa haruffa 500). Za a nuna shi ga mutane kafin su shiga.\n\nZa ka iya rubuta `Skip` idan ba ka son ƙara shi yanzu.",
    },
    "invalid_org_description": {
        "en": "Please keep the description under 500 characters, or type `Skip`.",
        "yo": "Jọwọ jẹ ki apejuwe naa kere ju awọn lẹta 500 lọ, tabi tẹ `Skip`.",
        "ig": "Biko mee ka nkọwa ahụ ghara ịgafe mkpụrụedemede 500, ma ọ bụ dee `Skip`.",
        "ha": "Da fatan bayanin ya kasance ƙasa da haruffa 500, ko ka rubuta `Skip`.",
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
}

def get_user_language(telegram_id):
    data = load_user_languages()
    language = data.get(str(telegram_id), "en")
    return language if language in LANGUAGES else "en"

def tr(update, key, **kwargs):
    language = get_user_language(update.effective_user.id)
    value = REG_TEXT.get(key, {}).get(language)
    if value is None:
        value = REG_TEXT.get(key, {}).get("en", key)
    return value.format(**kwargs)

def localized_main_keyboard(update):
    language = get_user_language(update.effective_user.id)
    return ReplyKeyboardMarkup(
        [
            [REG_TEXT["my_orgs"][language]],
            [REG_TEXT["join_org"][language]],
            [REG_TEXT["create_org"][language]],
        ],
        resize_keyboard=True
    )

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

LANGUAGE_TEXT = {
    "choose": {
        "en": "🌍 *Choose your language*\n\nPlease select your preferred language:",
        "yo": "🌍 *Yan ede re*\n\nJowo yan ede ti o fe lo:",
        "ig": "🌍 *Họrọ asụsụ gị*\n\nBiko họrọ asụsụ ị chọrọ iji:",
        "ha": "🌍 *Zaɓi harshenka*\n\nDa fatan zaɓi harshen da kake son amfani da shi:",
    },
    "saved": {
        "en": "✅ Language saved: *English*",
        "yo": "✅ A ti fipamọ ede rẹ: *Yoruba*",
        "ig": "✅ Ahọpụtala asụsụ gị: *Igbo*",
        "ha": "✅ An adana harshenka: *Hausa*",
    },
    "welcome": {
        "en": "👋 *Welcome to ContribHub!*",
        "yo": "👋 *A kaabo si ContribHub!*",
        "ig": "👋 *Nnọọ na ContribHub!*",
        "ha": "👋 *Barka da zuwa ContribHub!*",
    },
    "name": {
        "en": "👉 What is your full name?",
        "yo": "👉 Jowo, so oruko kikun re?",
        "ig": "👉 Biko, gini bụ aha gị zuru ezu?",
        "ha": "👉 Menene cikakken sunanka?",
    },
}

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
    text = LANGUAGE_TEXT["choose"]["en"]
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
        LANGUAGE_TEXT["saved"][language],
        parse_mode="Markdown"
    )

    member = get_current_member(update)

    if member:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=(
                f"{LANGUAGE_TEXT['welcome'][language]}\n\n"
                f"{LANGUAGE_TEXT['saved'][language]}\n\n"
                "Send /start to continue."
            ),
            parse_mode="Markdown"
        )
    else:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=(
                f"{LANGUAGE_TEXT['welcome'][language]}\n\n"
                f"{LANGUAGE_TEXT['name'][language]}"
            ),
            parse_mode="Markdown"
        )



async def language_command(update, context):
    await show_language_selection(update, context)


# ============================================================
# START
# ============================================================


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    pending_code = get_invite_code_from_start(context)
    context.user_data.clear()

    if pending_code:
        organization = get_organization_by_invite_code(pending_code)
        if organization:
            context.user_data["pending_invite_code"] = pending_code
        else:
            context.user_data["invalid_invite_link"] = True

    user_id = update.effective_user.id
    member = get_current_member(update)

    if str(user_id) not in load_user_languages():
        await show_language_selection(update, context)
        return MAIN_MENU

    language = get_user_language(user_id)

    if member:
        if context.user_data.get("invalid_invite_link"):
            await update.message.reply_text(
                REG_TEXT["invite_invalid"][language]
            )
            return await show_organizations(update, context)

        if context.user_data.get("pending_invite_code"):
            organization = get_organization_by_invite_code(
                context.user_data["pending_invite_code"]
            )
            if organization:
                return await prompt_invite_join(
                    update,
                    context,
                    organization
                )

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
        return await show_main_menu(update)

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

        pending_code = context.user_data.get("pending_invite_code")
        if pending_code:
            organization = get_organization_by_invite_code(pending_code)
            if organization:
                return await prompt_invite_join(
                    update,
                    context,
                    organization
                )

        return await show_main_menu(update)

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
        return await show_main_menu(update)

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

    if choice == "🏠 Main Menu":

        return await show_main_menu(update)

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
            "Organization not found."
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

async def show_organization_dashboard(
    update,
    context,
    organization=None
):

    member = get_current_member(update)

    if not organization:

        organization = get_organization_by_id(
            context.user_data.get(
                "organization_id"
            )
        )

    if not organization:

        await update.effective_message.reply_text(
            "Organization not found."
        )

        return ConversationHandler.END

    admin = is_admin(
        member,
        organization
    )

    context.user_data[
        "is_admin"
    ] = admin

    if admin:

        keyboard = ReplyKeyboardMarkup(
            [
                ["➕ Create Contribution"],
                ["👥 Members"],
                ["💰 Contributions"],
                ["📊 Reports"],
                ["⚙️ Settings"],
                ["🔄 Switch Organization"]
            ],
            resize_keyboard=True
        )

        description = organization["description"] if "description" in organization.keys() else ""
        description_text = f"\n📝 {description}" if description else ""

        await update.effective_message.reply_text(
            f"🏢 *{organization['name']}*{description_text}\n\n"
            "👑 Organization Administrator\n\n"
            "What would you like to manage?",
            reply_markup=keyboard,
            parse_mode="Markdown"
        )

    else:

        keyboard = ReplyKeyboardMarkup(
            [
                ["💰 My Contributions"],
                ["📅 Outstanding"],
                ["📊 My History"],
                ["🔄 Switch Organization"]
            ],
            resize_keyboard=True
        )

        description = organization["description"] if "description" in organization.keys() else ""
        description_text = f"\n📝 {description}" if description else ""

        await update.effective_message.reply_text(
            f"🏢 *{organization['name']}*{description_text}\n\n"
            "👤 Organization Member\n\n"
            "What would you like to view?",
            reply_markup=keyboard,
            parse_mode="Markdown"
        )

    return ORG_MENU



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

    try:
        member_id = int(query.data.split(":")[1])
    except (IndexError, ValueError):
        await query.edit_message_text("❌ Invalid member.")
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
        await query.edit_message_text("❌ Member not found.")
        return

    total, paid, missed, pending, rate = get_member_stats(
        member_id,
        organization_id
    )

    rows = get_member_recent_obligations(
        member_id,
        organization_id
    )

    message = (
        f"👤 *{member_item['full_name']}*\n\n"
        "📊 *Contribution Overview*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Total records: {total}\n"
        f"🟢 Paid: {paid}\n"
        f"🟡 Pending: {pending}\n"
        f"🔴 Missed: {missed}\n"
        f"📈 Payment rate: {rate:.1f}%\n\n"
    )

    if rows:
        message += "📋 *Recent Contributions*\n"
        message += "━━━━━━━━━━━━━━━━━━\n"

        for row in rows:
            if row["status"] == "paid":
                icon, label = "🟢", "Paid"
            elif row["status"] == "missed":
                icon, label = "🔴", "Missed"
            elif row["status"] == "payment_submitted":
                icon, label = "🔵", "Submitted"
            else:
                icon, label = "🟡", "Pending"

            message += (
                f"{icon} {row['scheme_name']} — "
                f"₦{row['amount']:,.2f}\n"
                f"   {row['due_date']} · {label}\n"
            )
    else:
        message += "No contribution records yet."

    await query.edit_message_text(
        message,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(
                "⬅️ Back to Members",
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

        await query.edit_message_text(
            f"👥 *Members — {organization['name']}*\n\n"
            "Use the buttons in the Telegram menu to continue.",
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

    # --------------------------------------------------------
    # SWITCH
    # --------------------------------------------------------

    if choice == "🔄 Switch Organization":

        return await show_organizations(
            update,
            context
        )

    # ========================================================
    # ADMIN — CREATE CONTRIBUTION
    # ========================================================

    if choice == "➕ Create Contribution":

        if not is_admin(
            member,
            organization
        ):

            await update.message.reply_text(
                "❌ Only the administrator can do this."
            )

            return ORG_MENU

        await update.message.reply_text(
            "➕ *Create Contribution*\n\n"
            "What should this contribution be called?\n\n"
            "Example:\n"
            "Weekly Welfare",
            parse_mode="Markdown"
        )

        return SCHEME_NAME

    # ========================================================
    # ADMIN — MEMBERS
    # ========================================================

    if choice == "👥 Members":

        members = get_organization_members(
            organization_id
        )

        if not members:
            await update.message.reply_text(
                f"👥 *Members — {organization['name']}*\n\n"
                "No members have joined yet.",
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
            f"👥 *Members — {organization['name']}*\n\n"
            f"Total members: *{len(members)}*\n\n"
            "🟢 No outstanding issue\n"
            "🟡 Pending\n"
            "🔴 Has missed contribution\n"
            "⚪ No contribution record yet\n\n"
            "Tap a member to view their details.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

        return ORG_MENU

    # ========================================================
    # ADMIN — CONTRIBUTIONS
    # ========================================================

    if choice == "💰 Contributions":

        submissions = get_pending_payment_submissions(
            organization_id
        )

        if not submissions:

            await update.message.reply_text(
                "💰 *Payment Submissions*\n\n"
                "There are no payments waiting "
                "for verification.",
                parse_mode="Markdown"
            )

            return ORG_MENU

        for submission in submissions:

            keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "✅ Confirm",
                        callback_data=(
                            f"confirm:{submission['id']}"
                        )
                    ),
                    InlineKeyboardButton(
                        "❌ Reject",
                        callback_data=(
                            f"reject:{submission['id']}"
                        )
                    )
                ]
            ])

            await update.message.reply_text(
                f"💰 *Payment Submission*\n\n"
                f"👤 {submission['full_name']}\n"
                f"📝 {submission['scheme_name']}\n"
                f"💵 ₦{submission['amount']:,.2f}\n"
                f"📅 Due: {submission['due_date']}\n"
                f"💳 Method: {submission['payment_method']}\n"
                f"🔖 Reference: "
                f"{submission['payment_reference']}",
                reply_markup=keyboard,
                parse_mode="Markdown"
            )

        return ORG_MENU

    # ========================================================
    # ADMIN — REPORTS
    # ========================================================

    if choice == "📊 Reports":

        await update.message.reply_text(
            "📊 *Reports*\n\n"
            "Full contribution reports will be added "
            "in the next stage.",
            parse_mode="Markdown"
        )

        return ORG_MENU

    # ========================================================
    # ADMIN — SETTINGS
    # ========================================================

    if choice == "⚙️ Settings":

        await update.message.reply_text(
            "⚙️ *Organization Settings*\n\n"
            "Settings will be added later.",
            parse_mode="Markdown"
        )

        return ORG_MENU

    # ========================================================
    # MEMBER — OUTSTANDING
    # ========================================================

    if choice == "📅 Outstanding":

        return await show_member_obligations(
            update,
            context,
            only_outstanding=True
        )

    # ========================================================
    # MEMBER — MY CONTRIBUTIONS
    # ========================================================

    if choice == "💰 My Contributions":

        return await show_member_obligations(
            update,
            context,
            only_outstanding=False
        )

    # ========================================================
    # MEMBER — HISTORY
    # ========================================================

    if choice == "📊 My History":

        contributions = get_member_contributions(
            member["id"]
        )

        if not contributions:

            await update.message.reply_text(
                "📊 *My History*\n\n"
                "You don't have any confirmed "
                "contributions yet.",
                parse_mode="Markdown"
            )

            return ORG_MENU

        message = "📊 *My Contribution History*\n\n"

        for contribution in contributions:

            message += (
                f"🟢 {contribution['scheme_name']}\n"
                f"₦{contribution['amount']:,.2f}\n"
                f"{contribution['contribution_date']}\n\n"
            )

        await update.message.reply_text(
            message,
            parse_mode="Markdown"
        )

        return ORG_MENU

    await update.message.reply_text(
        "Please choose an option from the menu."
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
            "🎉 You have no contribution obligations "
            "to display."
        )

        return ORG_MENU

    for obligation in obligations:

        status_display = {
            "pending": "🟡 Pending",
            "payment_submitted": "🔵 Payment Submitted",
            "paid": "🟢 Paid",
            "missed": "🔴 Missed"
        }

        status = status_display.get(
            obligation["status"],
            obligation["status"]
        )

        message = (
            f"📝 *{obligation['scheme_name']}*\n\n"
            f"💵 Amount: ₦{obligation['amount']:,.2f}\n"
            f"📅 Due: {obligation['due_date']}\n"
            f"📌 Status: {status}\n"
        )

        keyboard = None

        if obligation["status"] == "pending":

            keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "✅ I Paid",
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
            "❌ Contribution obligation not found."
        )

        return

    member = get_current_member(
        update
    )

    if obligation["member_id"] != member["id"]:

        await query.message.reply_text(
            "❌ This contribution does not belong to you."
        )

        return

    context.user_data[
        "payment_obligation_id"
    ] = obligation_id

    keyboard = ReplyKeyboardMarkup(
        [
            ["💵 Cash"],
            ["🏦 Bank Transfer"],
            ["📱 Other"]
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )

    await query.message.reply_text(
        "💳 *How did you make this payment?*",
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

    valid_methods = [
        "💵 Cash",
        "🏦 Bank Transfer",
        "📱 Other"
    ]

    if method not in valid_methods:

        await update.message.reply_text(
            "Please choose a payment method."
        )

        return PAYMENT_METHOD

    context.user_data[
        "payment_method"
    ] = method

    await update.message.reply_text(
        "🔖 *Payment Reference*\n\n"
        "Enter a payment reference, receipt number, "
        "or short description.\n\n"
        "If you paid by cash, you can type:\n"
        "`Cash payment`",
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
            "Something went wrong. "
            "Please try again."
        )

        return ORG_MENU

    updated = submit_payment(
        obligation_id,
        method,
        reference
    )

    if not updated:

        await update.message.reply_text(
            "⚠️ This payment has already been "
            "submitted or processed."
        )

        return ORG_MENU

    await update.message.reply_text(
        "🔵 *Payment submitted!*\n\n"
        "Your payment has been sent to the "
        "organization administrator for verification.\n\n"
        "You'll see it as *Paid* once it is confirmed.",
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

    context.user_data["organization_name"] = name

    await update.message.reply_text(
        tr(update, "org_description_prompt"),
        parse_mode="Markdown"
    )

    return ORG_DESCRIPTION


async def create_organization_with_description(update, context):
    description = update.message.text.strip()

    if len(description) > 500:
        await update.message.reply_text(
            tr(update, "invalid_org_description")
        )
        return ORG_DESCRIPTION

    if description.lower() == "skip":
        description = ""

    name = context.user_data.get("organization_name")
    if not name:
        await update.message.reply_text(
            tr(update, "create_error")
        )
        return MAIN_MENU

    member = get_current_member(update)

    while True:
        invite_code = "CH-" + secrets.token_hex(3).upper()
        if not get_organization_by_invite_code(invite_code):
            break

    try:
        organization_id = create_organization(
            name,
            invite_code,
            member["id"],
            description
        )

        add_member_to_organization(
            organization_id,
            member["id"]
        )

        organization = get_organization_by_id(organization_id)
        context.user_data["organization_id"] = organization_id
        context.user_data.pop("organization_name", None)

        invite_link = await get_invite_link(
            context,
            invite_code
        )
        share_url = get_invite_share_url(
            invite_link,
            name
        )
        language = get_user_language(update.effective_user.id)

        invite_keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    REG_TEXT["invite_link_share"][language],
                    url=share_url
                )
            ],
            [
                InlineKeyboardButton(
                    "🔗 Open Invite Link",
                    url=invite_link
                )
            ]
        ])

        description_text = ""
        if description:
            description_text = f"\n\n📝 *Description:*\n{description}"

        await update.message.reply_text(
            tr(update, "created", name=name, code=invite_code)
            + description_text
            + "\n\n"
            + tr(update, "invite_link_title")
            + "\n\n"
            + tr(update, "invite_link_created")
            + f"\n\n`{invite_link}`",
            reply_markup=invite_keyboard,
            parse_mode="Markdown",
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
        return ORG_DESCRIPTION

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

    return await complete_organization_join(
        update,
        context,
        organization
    )


async def invite_link_callback(update, context):
    query = update.callback_query
    await query.answer()

    language = get_user_language(update.effective_user.id)

    if query.data == "orgjoin_cancel":
        context.user_data.pop("pending_invite_code", None)
        await query.edit_message_text(
            REG_TEXT["invite_cancelled"][language]
        )
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=REG_TEXT["main_menu_title"][language],
            reply_markup=localized_main_keyboard(update),
            parse_mode="Markdown"
        )
        return

    organization_id = int(query.data.split(":", 1)[1])
    organization = get_organization_by_id(organization_id)

    if not organization:
        await query.edit_message_text(
            REG_TEXT["invite_invalid"][language]
        )
        return

    member = get_current_member(update)
    if not member:
        await query.edit_message_text(
            tr(update, "account_missing")
        )
        return

    await query.edit_message_text(
        f"{REG_TEXT['invite_join_title'][language]}\n\n"
        f"Joining *{organization['name']}*...",
        parse_mode="Markdown"
    )

    await complete_organization_join(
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
            "Please enter a valid contribution name."
        )

        return SCHEME_NAME

    context.user_data[
        "scheme_name"
    ] = name

    await update.message.reply_text(
        "💰 How much should members contribute?\n\n"
        "Example:\n"
        "`500`",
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
            "Please enter a valid amount."
        )

        return SCHEME_AMOUNT

    context.user_data[
        "scheme_amount"
    ] = amount

    keyboard = ReplyKeyboardMarkup(
        [
            ["📅 Weekly"],
            ["🗓️ Monthly"],
            ["1️⃣ One-time"]
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )

    await update.message.reply_text(
        f"💵 Amount: ₦{amount:,.2f}\n\n"
        "How often should members contribute?",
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

    frequencies = {
        "📅 Weekly": "weekly",
        "🗓️ Monthly": "monthly",
        "1️⃣ One-time": "one-time"
    }

    if choice not in frequencies:

        await update.message.reply_text(
            "Please select Weekly, Monthly or One-time."
        )

        return SCHEME_FREQUENCY

    frequency = frequencies[choice]

    context.user_data[
        "scheme_frequency"
    ] = frequency

    if frequency == "weekly":

        keyboard = ReplyKeyboardMarkup(
            [
                ["Monday", "Tuesday"],
                ["Wednesday", "Thursday"],
                ["Friday", "Saturday"],
                ["Sunday"]
            ],
            resize_keyboard=True,
            one_time_keyboard=True
        )

        await update.message.reply_text(
            "Which day is the contribution due?",
            reply_markup=keyboard
        )

        return SCHEME_DUE_DAY

    if frequency == "monthly":

        await update.message.reply_text(
            "Which day of the month is it due?\n\n"
            "Enter a number from 1 to 31.\n\n"
            "Example: `25`",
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

    frequency = context.user_data.get(
        "scheme_frequency"
    )

    if frequency == "weekly":

        days = [
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
            "Sunday"
        ]

        if value not in days:

            await update.message.reply_text(
                "Please select a valid day."
            )

            return SCHEME_DUE_DAY

    elif frequency == "monthly":

        try:

            day = int(value)

            if day < 1 or day > 31:
                raise ValueError

            value = str(day)

        except ValueError:

            await update.message.reply_text(
                "Please enter a number between 1 and 31."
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

    if not is_admin(
        member,
        organization
    ):

        await update.message.reply_text(
            "❌ Only the administrator can create "
            "contribution schemes."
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

        await update.message.reply_text(
            "🎉 *Contribution created successfully!*\n\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"📝 {name}\n"
            f"💵 ₦{amount:,.2f}\n"
            f"🔄 {frequency.title()}\n"
            f"📅 {due_day}\n"
            "━━━━━━━━━━━━━━━━━━\n\n"
            f"👥 Obligations created for "
            f"*{number_created} member(s)*.",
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
            "Something went wrong while creating "
            "the contribution."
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
            "Payment record not found."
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
            "❌ Only the organization administrator "
            "can verify payments."
        )

        return

    if action == "confirm":

        updated = confirm_payment(
            obligation_id
        )

        if updated:

            await query.message.edit_text(
                "🟢 *Payment Confirmed*\n\n"
                f"👤 {obligation['full_name']}\n"
                f"📝 {obligation['scheme_name']}\n"
                f"💵 ₦{obligation['amount']:,.2f}\n\n"
                "The contribution has been recorded.",
                parse_mode="Markdown"
            )

            # Notify member
            try:

                await context.bot.send_message(
                    chat_id=obligation["telegram_id"],
                    text=(
                        "🟢 *Payment Confirmed!*\n\n"
                        f"Your ₦{obligation['amount']:,.2f} "
                        f"contribution for "
                        f"*{obligation['scheme_name']}* "
                        "has been confirmed.\n\n"
                        "Thank you! 🙌"
                    ),
                    parse_mode="Markdown"
                )

            except Exception as error:

                print(
                    f"Notification error: {error}"
                )

    elif action == "reject":

        updated = reject_payment(
            obligation_id
        )

        if updated:

            await query.message.edit_text(
                "❌ *Payment Rejected*\n\n"
                f"👤 {obligation['full_name']}\n"
                f"📝 {obligation['scheme_name']}\n\n"
                "The payment has been returned to "
                "Pending status.",
                parse_mode="Markdown"
            )

            try:

                await context.bot.send_message(
                    chat_id=obligation["telegram_id"],
                    text=(
                        "⚠️ *Payment Not Confirmed*\n\n"
                        f"Your payment submission for "
                        f"*{obligation['scheme_name']}* "
                        "was not confirmed by the administrator.\n\n"
                        "Please contact your organization "
                        "administrator."
                    ),
                    parse_mode="Markdown"
                )

            except Exception as error:

                print(
                    f"Notification error: {error}"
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

                await context.bot.send_message(

                    chat_id=obligation[
                        "telegram_id"
                    ],

                    text=(
                        "🔔 *Contribution Due Today*\n\n"

                        f"📝 "
                        f"{obligation['scheme_name']}\n"

                        f"💵 "
                        f"₦{obligation['amount']:,.2f}\n"

                        f"📅 Due today\n\n"

                        "Please make your contribution "
                        "and tap *I Paid* when you're done."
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

                await context.bot.send_message(

                    chat_id=obligation[
                        "telegram_id"
                    ],

                    text=(
                        "🔔 *Contribution Reminder*\n\n"

                        f"📝 "
                        f"{obligation['scheme_name']}\n"

                        f"💵 "
                        f"₦{obligation['amount']:,.2f}\n"

                        f"📅 Due tomorrow\n\n"

                        "Please remember to make "
                        "your contribution."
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

                await context.bot.send_message(

                    chat_id=obligation[
                        "telegram_id"
                    ],

                    text=(
                        "🔴 *Contribution Missed*\n\n"

                        f"📝 "
                        f"{obligation['scheme_name']}\n"

                        f"💵 "
                        f"₦{obligation['amount']:,.2f}\n"

                        f"📅 Due: "
                        f"{obligation['due_date']}\n\n"

                        "Your contribution has been "
                        "marked as *Missed*."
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
        "❌ Action cancelled.\n\n"
        "Type /start to begin again.",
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

            ORG_DESCRIPTION: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    create_organization_with_description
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

    application.add_handler(
        CallbackQueryHandler(
            invite_link_callback,
            pattern=r"^orgjoin:"
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            invite_link_callback,
            pattern=r"^orgjoin_cancel$"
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