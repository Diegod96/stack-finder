import type { Report } from "@/api";
import { day, STORY_SOURCES } from "@/facts";
import { Logo, Out } from "./ui";

export function Stories({ report }: { report: Report }) {
  const stories = report.stories ?? [];
  const told = report.products.filter((p) => stories.some((s) => s.product_id === p.id));
  const quiet = report.products.filter((p) => !told.includes(p));
  const failed = quiet.filter((p) => report.stories_failed?.includes(p.id));
  const none = quiet.filter((p) => !failed.includes(p));
  const sources = new Set(stories.map((s) => s.source));
  /** Said once when it is the same for all of them. */
  const from = sources.size === 1 ? STORY_SOURCES[stories[0].source] : undefined;
  const names = (products: Report["products"]) => products.map((p) => p.name).join(", ");
  if (!told.length && !failed.length) return null;
  return (
    <section className="card pad" aria-labelledby="stories">
      <h2 id="stories">What people say</h2>
      <p className="sub">
        Links to other people’s experiences. They never change the pick.{from && ` All from ${from}.`}
      </p>
      {told.length > 0 && (
        <details>
          <summary>{stories.length} stories about {told.length} tools</summary>
          <ul className="stories">
            {told.map((product) => (
              <li key={product.id}>
                <h3 className="named">
                  <Logo product={product} />
                  {product.name}
                </h3>
                <ul>
                  {stories
                    .filter((s) => s.product_id === product.id)
                    .map((s) => (
                      <li key={s.url}>
                        <Out href={s.url}>{s.title}</Out>
                        <span className="row sub">
                          {!from && STORY_SOURCES[s.source]}
                          <time dateTime={s.published_at}>{day(s.published_at)}</time>
                          {s.has_referral && (
                            <span className="badge amber" title="The writer may be paid if you sign up">
                              Referral link
                            </span>
                          )}
                        </span>
                      </li>
                    ))}
                </ul>
              </li>
            ))}
          </ul>
        </details>
      )}
      {quiet.length > 0 && (
        <div className="foot-note">
          {failed.length > 0 && <p>Could not load stories for {names(failed)}.</p>}
          {none.length > 0 && (
            <p>
              {report.stories_failed ? "None found" : "None saved"} for {names(none)}.
            </p>
          )}
        </div>
      )}
    </section>
  );
}
