/**
 * Where a payment gateway sends the person back to. The address carries the order's
 * reference and whatever the gateway added; the server checks with the gateway itself
 * and, if the money arrived, adds the tests. Opening this page twice is harmless.
 */

import { Link, useSearchParams } from "react-router-dom";

import { CheckIcon } from "../components/Icons";
import { GoIcon } from "../components/Motion";
import { Empty, ErrorNote, Skeleton } from "../components/States";
import { api, takeAfterPaying } from "../lib/api";
import { plural } from "../lib/format";
import { useLoad, useTitle } from "../lib/hooks";
import type { Billing } from "../lib/types";

type Confirmed = { paid: boolean; tests: number; amount: number; allowance: Billing };

export function Paid() {
  const [search] = useSearchParams();
  const reference = search.get("reference") ?? "";
  useTitle("Payment");

  const checked = useLoad(() => {
    const data: Record<string, string> = {};
    search.forEach((value, key) => {
      if (key !== "reference") data[key] = value;
    });
    return api<Confirmed>("POST", "/api/billing/confirm", { reference, data });
  }, [reference]);

  if (!reference) {
    return <Empty title="There is no payment to check." action={<Link className="btn" to="/">Go home</Link>} />;
  }
  if (checked.error) {
    return (
      <>
        <header className="head">
          <h1>Payment not confirmed</h1>
        </header>
        <ErrorNote message={checked.error} onRetry={checked.reload} />
        <p className="ui muted paid__note">No tests were added. If money left your account, press Try again in a minute.</p>
      </>
    );
  }
  if (!checked.data) return <Skeleton rows={3} />;

  const { tests, amount, allowance } = checked.data;
  const back = takeAfterPaying();
  return (
    <div className="page-enter">
      <section className="paid opens" aria-live="polite">
        <span className="paid__tick" aria-hidden="true">
          <CheckIcon />
        </span>
        <h1>Payment received</h1>
        <p className="lead">
          Rs {amount} paid. {plural(tests, "test")} added: you now have {plural(allowance.credits, "test")} to sit.
        </p>
        <div className="paper__actions paid__actions">
          <Link className="btn paper__start" to={back ?? "/"} replace>
            {back ? "Go to the test" : "Go home"}
            <GoIcon />
          </Link>
        </div>
      </section>
    </div>
  );
}
