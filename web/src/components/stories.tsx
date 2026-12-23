import type { Report } from "@/api";
import { day, STORY_SOURCES } from "@/facts";
import { Logo, Out } from "./ui";

export function Stories({ report }: { report: Report }) {
  const stories = report.stories ?? [];
  const told = report.products.filter((p) => stories.some((s) => s.product_id === p.id));
  const quiet = report.products.filter((p) => !told.includes(p));
  return (
    <section className="card pad" aria-labelledby="stories">
      <h2 id="stories">What people say</h2>
      <p className="sub">Links to other people’s experiences. They never change the pick.</p>
      {told.length > 0 && (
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
                        {STORY_SOURCES[s.source]}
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
      )}
      {!told.length ? (
        <p className="empty">No stories were saved with this report.</p>
      ) : (
        quiet.length > 0 && <p className="foot-note">None found for {quiet.map((p) => p.name).join(", ")}.</p>
      )}
    </section>
  );
}
