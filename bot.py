import os
from dataclasses import dataclass, field
from typing import List, Optional, Set, Tuple

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)

RANKS = ["6", "7", "8", "9", "10", "J", "Q", "K", "A"]
SUITS = ["S", "H", "D", "C"]  # ♠ ♥ ♦ ♣
SUIT_TO_SYMBOL = {"S": "♠", "H": "♥", "D": "♦", "C": "♣"}
RANK_TO_VALUE = {"6": 6, "7": 7, "8": 8, "9": 9, "10": 10, "J": 11, "Q": 12, "K": 13, "A": 14}

def card_label(c: str) -> str:
    r, s = c[:-1], c[-1]
    return f"{r}{SUIT_TO_SYMBOL[s]}"

def beats(def_card: str, atk_card: str, trump: str) -> bool:
    ar, asu = atk_card[:-1], atk_card[-1]
    dr, dsu = def_card[:-1], def_card[-1]
    if dsu == asu:
        return RANK_TO_VALUE[dr] > RANK_TO_VALUE[ar]
    if dsu == trump and asu != trump:
        return True
    return False

@dataclass
class State:
    trump: Optional[str] = None
    role: str = "attack"
    hand: Set[str] = field(default_factory=set)
    table_atk: List[str] = field(default_factory=list)
    table_def: List[str] = field(default_factory=list)

USER_STATE: dict[int, State] = {}

def get_state(user_id: int) -> State:
    if user_id not in USER_STATE:
        USER_STATE[user_id] = State()
    return USER_STATE[user_id]

def main_menu_kb(st: State) -> InlineKeyboardMarkup:
    trump_row = [
        InlineKeyboardButton(f"Козырь {SUIT_TO_SYMBOL[s]}" + (" ✅" if st.trump == s else ""),
                             callback_data=f"trump:{s}")
        for s in SUITS
    ]
    role_row = [
        InlineKeyboardButton("Я атакую ✅" if st.role == "attack" else "Я атакую",
                             callback_data="role:attack"),
        InlineKeyboardButton("Я отбиваюсь ✅" if st.role == "defend" else "Я отбиваюсь",
                             callback_data="role:defend"),
    ]
    kb = [
        trump_row,
        role_row,
        [
            InlineKeyboardButton("🂠 Мои карты", callback_data="open:hand"),
            InlineKeyboardButton("🃏 Стол", callback_data="open:table"),
        ],
        [
            InlineKeyboardButton("🔥 Подсказать ход", callback_data="solve"),
        ],
        [
            InlineKeyboardButton("🧹 Очистить стол", callback_data="clear:table"),
            InlineKeyboardButton("♻️ Сбросить всё", callback_data="clear:all"),
        ]
    ]
    return InlineKeyboardMarkup(kb)

def cards_grid(prefix: str, selected: Set[str]) -> InlineKeyboardMarkup:
    kb = []
    for s in SUITS:
        row = []
        for r in RANKS:
            c = f"{r}{s}"
            mark = "✅" if c in selected else ""
            row.append(InlineKeyboardButton(f"{card_label(c)}{mark}", callback_data=f"{prefix}:{c}"))
        kb.append(row)
    kb.append([InlineKeyboardButton("⬅️ Назад", callback_data="back:menu")])
    return InlineKeyboardMarkup(kb)

def table_menu_kb(st: State) -> InlineKeyboardMarkup:
    kb = [
        [InlineKeyboardButton("➕ Добавить атаку", callback_data="open:table_atk"),
         InlineKeyboardButton("➕ Добавить защиту", callback_data="open:table_def")],
        [InlineKeyboardButton("🧹 Очистить стол", callback_data="clear:table"),
         InlineKeyboardButton("⬅️ Назад", callback_data="back:menu")],
    ]
    return InlineKeyboardMarkup(kb)

def summary_text(st: State) -> str:
    trump = SUIT_TO_SYMBOL.get(st.trump, "—")
    role = "Атака" if st.role == "attack" else "Защита"
    hand = " ".join(sorted([card_label(c) for c in st.hand])) or "—"
    atk = " ".join(card_label(c) for c in st.table_atk) or "—"
    deff = " ".join(card_label(c) for c in st.table_def) or "—"
    return (
        f"🎮 Подкидной 1×1 (36)\n"
        f"🃏 Козырь: {trump}\n"
        f"⚔️ Роль: {role}\n\n"
        f"🂠 Мои карты: {hand}\n"
        f"🃏 Стол (атака): {atk}\n"
        f"🛡️ Стол (защита): {deff}\n"
    )

def solve_attack(st: State) -> str:
    if not st.trump:
        return "Сначала выбери козырь."
    if not st.hand:
        return "Добавь свои карты."
    non_trumps = [c for c in st.hand if c[-1] != st.trump]
    def score(c: str):
        r, s = c[:-1], c[-1]
        return (0 if s != st.trump else 1, RANK_TO_VALUE[r])
    choice = sorted(non_trumps or list(st.hand), key=score)[0]
    ranks_on_table = {c[:-1] for c in st.table_atk + st.table_def}
    if ranks_on_table:
        candidates = [c for c in st.hand if c[:-1] in ranks_on_table]
        if candidates:
            choice = sorted(candidates, key=score)[0]
            return f"✅ Подкинь: {card_label(choice)}"
        else:
            return "❌ Сейчас подкинуть нельзя."
    return f"✅ Начинай с: {card_label(choice)}"

def solve_defend(st: State) -> str:
    if not st.trump:
        return "Сначала выбери козырь."
    if not st.hand:
        return "Добавь свои карты."
    if not st.table_atk:
        return "Добавь карты атаки на стол."
    temp_hand = set(st.hand)
    steps = []
    for atk in st.table_atk[len(st.table_def):]:
        options = [c for c in temp_hand if beats(c, atk, st.trump)]
        if not options:
            return "✅ Лучше взять — безопаснее."
        pick = sorted(options, key=lambda c: (c[-1] == st.trump, RANK_TO_VALUE[c[:-1]]))[0]
        steps.append(f"{card_label(atk)} → {card_label(pick)}")
        temp_hand.remove(pick)
    return "✅ Отбивайся:\n" + "\n".join(steps)

def solve(st: State) -> str:
    return solve_attack(st) if st.role == "attack" else solve_defend(st)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    st = get_state(update.effective_user.id)
    await update.message.reply_text(summary_text(st), reply_markup=main_menu_kb(st))

async def on_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    st = get_state(q.from_user.id)
    d = q.data

    if d.startswith("trump:"):
        st.trump = d.split(":")[1]
    elif d.startswith("role:"):
        st.role = d.split(":")[1]
    elif d == "open:hand":
        await q.edit_message_text("Мои карты:", reply_markup=cards_grid("hand", st.hand))
        return
    elif d.startswith("hand:"):
        c = d.split(":")[1]
        st.hand.symmetric_difference_update({c})
        await q.edit_message_reply_markup(reply_markup=cards_grid("hand", st.hand))
        return
    elif d == "open:table":
        await q.edit_message_text("Стол:", reply_markup=table_menu_kb(st))
        return
    elif d == "open:table_atk":
        await q.edit_message_text("Карты атаки:", reply_markup=cards_grid("atk", set(st.table_atk)))
        return
    elif d.startswith("atk:"):
        c = d.split(":")[1]
        if c in st.table_atk: st.table_atk.remove(c)
        else: st.table_atk.append(c)
        await q.edit_message_reply_markup(reply_markup=cards_grid("atk", set(st.table_atk)))
        return
    elif d == "open:table_def":
        await q.edit_message_text("Карты защиты:", reply_markup=cards_grid("def", set(st.table_def)))
        return
    elif d.startswith("def:"):
        c = d.split(":")[1]
        if c in st.table_def: st.table_def.remove(c)
        else: st.table_def.append(c)
        await q.edit_message_reply_markup(reply_markup=cards_grid("def", set(st.table_def)))
        return
    elif d == "solve":
        await q.edit_message_text(summary_text(st) + "\n🤖 " + solve(st), reply_markup=main_menu_kb(st))
        return
    elif d == "clear:table":
        st.table_atk.clear()
        st.table_def.clear()
    elif d == "clear:all":
        USER_STATE[q.from_user.id] = State()

    await q.edit_message_text(summary_text(st), reply_markup=main_menu_kb(st))

def run():
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT_TOKEN is not set")
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(on_cb))
    app.run_polling()

if __name__ == "__main__":
    run()
