import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../lib/api";
import { formatINR } from "../lib/events";
import type { OrderResponse, PaymentTransaction, PreviewOrderResponse } from "../types/api";
import { PriceDetails } from "./PriceDetails";

export type PaymentPageTarget =
  | { kind: "CART"; quote: PreviewOrderResponse }
  | { kind: "POD" | "RECEIPT"; order: OrderResponse };

interface PaymentPageProps {
  token: string;
  target: PaymentPageTarget;
  onBack: () => void;
  onViewOrder: (order: OrderResponse) => void;
}

export function PaymentPage({ token, target, onBack, onViewOrder }: PaymentPageProps) {
  const [receipt, setReceipt] = useState<PaymentTransaction | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const orderId = target.kind === "RECEIPT" ? target.order.id : null;

  useEffect(() => heading.current?.focus(), []);
  useEffect(() => {
    if (!orderId) return;
    let active = true;
    api.getPaymentTransaction(token, orderId)
      .then((transaction) => { if (active) setReceipt(transaction); })
      .catch(() => { if (active) setError("Could not load the transaction."); });
    return () => { active = false; };
  }, [orderId, token]);

  async function confirmPayment() {
    if (target.kind === "RECEIPT" || busy || receipt) return;
    setBusy(true);
    setError(null);
    try {
      const transaction = await api.confirmPayment(token, target.kind === "CART"
        ? { source: "CART", confirmation_id: target.quote.confirmation_id }
        : { source: "POD", order_id: target.order.id });
      setReceipt(transaction);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not confirm the simulated payment.");
    } finally {
      setBusy(false);
    }
  }

  const summary = receipt?.order ?? (target.kind === "CART" ? target.quote : target.order);
  const amount = receipt?.amount
    ?? (target.kind === "POD" ? target.order.balance_due ?? target.order.total : summary.total);

  return (
    <main className="payment-page">
      <header className="between">
        <h1 ref={heading} tabIndex={-1}>{orderId || receipt ? "Transaction" : "Payment"}</h1>
        {!receipt && <button type="button" className="btn btn-sm" disabled={busy} onClick={onBack}>
          Back
        </button>}
      </header>
      <section className="payment-summary" aria-label="Order summary">
        <h2>{summary.restaurant_name}</h2>
        <p className="muted">{summary.address_summary}</p>
        <ul>
          {summary.items.map((item) => (
            <li className="between" key={item.dish_id}>
              <span>{item.quantity} × {"name" in item ? item.name : item.dish_name}</span>
              <span>{formatINR(item.line_total)}</span>
            </li>
          ))}
        </ul>
        {summary.pricing && <PriceDetails subtotal={summary.subtotal} pricing={summary.pricing} />}
        <div className="between quote-total-row">
          <strong>{receipt ? "Transaction amount" : "Amount to pay"}</strong>
          <strong>{formatINR(amount)}</strong>
        </div>
      </section>

      {error && <p className="banner banner-error" role="alert">{error}</p>}
      {receipt ? (
        <section className="payment-summary" aria-label="Transaction receipt">
          <h2>{receipt.status === "REVERSED" ? "Payment reversed" : "Payment confirmed"}</h2>
          <dl>
            <div><dt>Transaction ID</dt><dd className="mono">{receipt.id}</dd></div>
            <div><dt>Order ID</dt><dd className="mono">{receipt.order.id}</dd></div>
            <div><dt>Recorded at</dt><dd>{new Date(receipt.created_at).toLocaleString()}</dd></div>
            {receipt.reversed_at && (
              <div><dt>Reversed at</dt><dd>{new Date(receipt.reversed_at).toLocaleString()}</dd></div>
            )}
          </dl>
          <p className="muted">Simulated transaction. No money was moved.</p>
          <button className="btn btn-primary" type="button" onClick={() => onViewOrder(receipt.order)}>
            View order
          </button>
        </section>
      ) : target.kind === "RECEIPT" ? (
        !error && <p role="status">Loading transaction…</p>
      ) : (
        <section aria-label="Confirm payment">
          <p className="muted">This payment is simulated. No money will be charged.</p>
          <button className="btn btn-primary btn-block" type="button" disabled={busy}
            onClick={() => void confirmPayment()}>
            {busy ? "Confirming…" : `Confirm payment · ${formatINR(amount)}`}
          </button>
        </section>
      )}
    </main>
  );
}