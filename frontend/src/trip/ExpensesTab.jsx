import { useEffect, useState } from "react";
import { useAuth } from "../auth/context.js";
import { DeleteIcon } from "../components/icons.jsx";
import { formatDay } from "../dates.js";
import { op } from "../store/ops.js";
import { dispatch } from "../store/store.js";
import { EXPENSE_CATEGORIES as CATEGORIES, categoryEmoji, categoryLabel, categoryName } from "./categories.js";
import { CURRENCIES, formatMoney, guessHomeCurrency, loadRates, toHome, totals } from "./currency.js";
import { personName } from "./people.js";
import { balances, settleUp } from "./split.js";
import { t, tn } from "../i18n.js";

// Expenses: each is entered in the currency actually paid (¥ in Japan), and
// totals are shown in the trip's home currency (₪), using the last known
// European Central Bank rates, which are also kept on the device for offline.

const LAST_CURRENCY_KEY = "ashito.lastCurrency";

export default function ExpensesTab({ trip }) {
  const { user } = useAuth();
  const members = trip.members ?? [];
  // Splitting only matters once someone else is on the trip.
  const shared = members.length > 1;
  const canEdit = trip.role !== "viewer";
  const name = (id) => personName(members, id, user?.id);
  const home = trip.home_currency ?? guessHomeCurrency();
  const [rates, setRates] = useState(null);
  const expenses = [...(trip.expenses ?? [])].sort((a, b) => (b.date ?? "").localeCompare(a.date ?? ""));

  useEffect(() => {
    let cancelled = false;
    loadRates(home).then((r) => !cancelled && setRates(r));
    return () => {
      cancelled = true;
    };
  }, [home]);

  const sum = totals(expenses, rates?.rates);
  const biggest = Math.max(1, ...Object.values(sum.byCategory));

  return (
    <div className="tab-body">
      <div className="expense-summary">
        <div>
          <span className="muted small">{t("Total spent")}</span>
          <strong className="expense-total">{formatMoney(sum.total, home)}</strong>
        </div>
        <label className="small">
          {t("Show in")}{" "}
          <select
            value={home}
            disabled={!canEdit}
            onChange={(e) => dispatch(op.updateTrip(trip.id, { home_currency: e.target.value }))}
            aria-label={t("Home currency")}
          >
            {CURRENCIES.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
      </div>

      {Object.keys(sum.byCategory).length > 0 && (
        <ul className="category-bars">
          {Object.entries(sum.byCategory)
            .sort((a, b) => b[1] - a[1])
            .map(([cat, value]) => (
              <li key={cat}>
                <span className="small">{categoryLabel(cat)}</span>
                <span className="bar-track">
                  <span className="bar-fill" style={{ width: `${(value / biggest) * 100}%` }} />
                </span>
                <span className="small">{formatMoney(value, home)}</span>
              </li>
            ))}
        </ul>
      )}
      {sum.unconverted.length > 0 && (
        <p className="muted small">
          {tn(sum.unconverted.length, "{n} expense not in the total:", "{n} expenses not in the total:")}{" "}
          {rates ? t("no exchange rate for that currency.") : t("exchange rates not loaded yet.")}
        </p>
      )}
      {rates?.date && <p className="muted small">{t("Rates from {date} (European Central Bank).", { date: rates.date })}</p>}

      {shared && <Balances expenses={expenses} members={members} rates={rates?.rates} home={home} name={name} />}

      {canEdit && <ExpenseForm trip={trip} members={shared ? members : null} me={user?.id} name={name} />}

      <ul className="expense-list">
        {expenses.map((e) => {
          const converted = e.currency !== home ? toHome(e.amount, e.currency, rates?.rates) : null;
          return (
            <li key={e.id} className="expense">
              <span className="expense-cat" aria-hidden="true">
                {categoryEmoji(e.category)}
              </span>
              <div className="stop-body">
                <span>{e.note || categoryName(e.category)}</span>
                <p className="muted small">
                  {e.date ? formatDay(e.date) : t("No date")}
                  {shared && ` · ${e.paid_by ? t("{name} paid", { name: name(e.paid_by) }) : t("who paid?")}`}
                  {shared && e.split_between?.length > 0 && ` · ${t("split: {names}", { names: e.split_between.map(name).join(", ") })}`}
                </p>
                {shared && canEdit && !e.paid_by && (
                  <select
                    className="small"
                    aria-label={t("Who paid")}
                    value=""
                    onChange={(ev) => dispatch(op.updateItem("expenses", trip.id, e.id, { paid_by: ev.target.value }))}
                  >
                    <option value="">{t("Who paid?")}</option>
                    {members.map((m) => (
                      <option key={m.user_id} value={m.user_id}>
                        {name(m.user_id)}
                      </option>
                    ))}
                  </select>
                )}
              </div>
              <div className="expense-amount">
                <strong>{formatMoney(e.amount, e.currency)}</strong>
                {converted != null && <span className="muted small">≈ {formatMoney(converted, home)}</span>}
              </div>
              {canEdit && (
                <button
                  aria-label={t("Delete expense")}
                  className="danger icon-only"
                  onClick={() => dispatch(op.deleteItem("expenses", trip.id, e.id))}
                >
                  <DeleteIcon />
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// Who owes whom, and the fewest payments that settle it (split.js).
function Balances({ expenses, members, rates, home, name }) {
  if (!rates) return <p className="muted small">{t("Balances appear once exchange rates have loaded.")}</p>;
  const { net, skipped } = balances(expenses, members, rates);
  const payments = settleUp(net);
  const money = (cents) => formatMoney(Math.abs(cents) / 100, home);
  return (
    <section className="balances" aria-label={t("Balances")}>
      <h3>{t("Balances")}</h3>
      <ul>
        {Object.entries(net).map(([id, cents]) => (
          <li key={id} className={cents > 0 ? "owed" : cents < 0 ? "owes" : ""}>
            <span>{name(id)}</span>
            <span>
              {cents === 0
                ? t("settled")
                : name(id) === t("You")
                  ? cents > 0
                    ? t("you get back {amount}", { amount: money(cents) })
                    : t("you owe {amount}", { amount: money(cents) })
                  : cents > 0
                    ? t("gets back {amount}", { amount: money(cents) })
                    : t("owes {amount}", { amount: money(cents) })}
            </span>
          </li>
        ))}
      </ul>
      {payments.length > 0 && (
        <>
          <h4 className="small">{t("To settle up")}</h4>
          <ul className="payments">
            {payments.map((p, i) => (
              <li key={i}>
                {name(p.from)} {name(p.from) === "You" ? "pay" : "pays"} {name(p.to) === "You" ? "you" : name(p.to)}:{" "}
                <strong>{money(p.cents)}</strong>
              </li>
            ))}
          </ul>
        </>
      )}
      {skipped.length > 0 && (
        <p className="muted small">
          {tn(
            skipped.length,
            "{n} expense not counted: who paid is not set, or there is no exchange rate for the currency.",
            "{n} expenses not counted: who paid is not set, or there is no exchange rate for the currency.",
          )}
        </p>
      )}
    </section>
  );
}

function ExpenseForm({ trip, members, me, name }) {
  const today = new Date().toISOString().slice(0, 10);
  const [amount, setAmount] = useState("");
  const [currency, setCurrency] = useState(() => {
    try {
      return localStorage.getItem(LAST_CURRENCY_KEY) || trip.home_currency || guessHomeCurrency();
    } catch {
      return trip.home_currency || guessHomeCurrency();
    }
  });
  const [category, setCategory] = useState("food");
  const [note, setNote] = useState("");
  const [date, setDate] = useState(today);
  // Shared trips: who paid (you, by default) and who shares it (everyone).
  const [paidBy, setPaidBy] = useState(me);
  const [sharers, setSharers] = useState(null); // null = everyone
  const everyone = members?.map((m) => m.user_id) ?? [];
  const sharing = sharers ?? everyone;
  const toggle = (id) => {
    const next = sharing.includes(id) ? sharing.filter((x) => x !== id) : [...sharing, id];
    setSharers(next.length === everyone.length ? null : next);
  };

  function add(e) {
    e.preventDefault();
    const value = Number(amount);
    if (!(value > 0) || (members && sharing.length === 0)) return;
    dispatch(
      op.createItem("expenses", trip.id, {
        amount: Math.round(value * 100) / 100,
        currency,
        category,
        note: note.trim() || null,
        date: date || null,
        ...(members ? { paid_by: paidBy ?? null, split_between: sharers } : {}),
      }),
    );
    try {
      localStorage.setItem(LAST_CURRENCY_KEY, currency); // next expense: same currency
    } catch {
      // fine
    }
    setAmount("");
    setNote("");
  }

  return (
    <form className="form expense-form" onSubmit={add}>
      <div className="form-row">
        <label className="grow">
          {t("Amount")}
          <input type="number" inputMode="decimal" min="0.01" step="0.01" required value={amount} onChange={(e) => setAmount(e.target.value)} />
        </label>
        <label>
          {t("Currency")}
          <select aria-label={t("Currency")} value={currency} onChange={(e) => setCurrency(e.target.value)}>
            {CURRENCIES.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="form-row">
        <label>
          {t("Category")}
          <select aria-label={t("Category")} value={category} onChange={(e) => setCategory(e.target.value)}>
            {Object.keys(CATEGORIES).map((value) => (
              <option key={value} value={value}>
                {categoryLabel(value)}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("Date")}
          <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </label>
      </div>
      <label>
        {t("Note")}
        <input maxLength={300} placeholder={t("Ramen at Ichiran")} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      {members && (
        <>
          <label>
            {t("Paid by")}
            <select value={paidBy ?? ""} onChange={(e) => setPaidBy(e.target.value)}>
              {members.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {name(m.user_id)}
                </option>
              ))}
            </select>
          </label>
          <fieldset className="split-between">
            <legend>{t("Split between")}</legend>
            {members.map((m) => (
              <label key={m.user_id} className="check">
                <input type="checkbox" checked={sharing.includes(m.user_id)} onChange={() => toggle(m.user_id)} />
                {name(m.user_id)}
              </label>
            ))}
          </fieldset>
        </>
      )}
      <button type="submit" className="primary">
        {t("Add expense")}
      </button>
    </form>
  );
}
