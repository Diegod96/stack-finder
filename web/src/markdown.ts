import type { Decision, Report } from "./api";
import {
  amount,
  amountCell,
  costCell,
  day,
  explanationFor,
  findPlan,
  goodToKnow,
  LEVELS,
  METRICS,
  money,
  needCell,
  neverSleeps,
  noTeams,
  number,
  oldPrice,
  planName,
  priceAgeNotice,
  result,
  RESULTS,
  SOURCES,
  STATUSES,
  STORY_SOURCES,
  tableMetrics,
  webLink,
  type Cell,
} from "./facts.ts";
import { ABOUT } from "./categories/index.ts";

/** Quotes and code are untrusted text, so nothing in them may act as Markdown or HTML. */
export function plain(text: string): string {
  return text.replace(/\s+/g, " ").trim().replace(/[\\`*_[\]<>|#~&]/g, "\\$&");
}

function link(text: string, url: string): string {
  const href = webLink(url);
  return href ? `[${plain(text)}](${href.replace(/[()|]/g, (c) => `%${c.charCodeAt(0).toString(16)}`)})` : plain(text);
}

function table(head: string[], rows: string[][]): string {
  return [head, head.map(() => "---"), ...rows].map((r) => `| ${r.join(" | ")} |`).join("\n");
}

function words(cell: Cell): string {
  const label = cell.status && STATUSES[cell.status];
  return plain(label && label !== cell.text ? `${cell.text} (${label.toLowerCase()})` : cell.text);
}

/** The whole decision as one file. Everything comes from the answer on screen. */
export function decisionMarkdown(report: Report, decision: Decision): string {
  const { inputs } = decision;
  const { products, project } = report;
  const needs = inputs.needs.filter((n) => n.categories.includes(inputs.category));
  const metrics = tableMetrics(products, inputs.category);
  const about = ABOUT[inputs.category];
  const name = (id: string) => plain(planName(products, id));
  const explanation = explanationFor(report, decision);
  const out: string[] = [];
  const add = (...blocks: string[]) => out.push(...blocks);

  add(`# Choosing ${about.article} ${about.noun} for ${plain(project.name)}`);
  if (report.recorded) add(`**From a recorded run, ${day(report.created_at)}.**`);
  add(`Facts as of ${day(report.created_at)}. ${plain(project.summary)}`);

  add("## The answer");
  const notice = priceAgeNotice(report, decision, Date.now());
  if (notice) add(`**${notice}**`);
  if (decision.pick) {
    const row = result(decision, decision.pick);
    add(`**${name(decision.pick)}**, ${costCell(row, findPlan(products, decision.pick).plan).text} a month`);
  } else if (decision.outcome === "tie") {
    add(`**A tie:** ${decision.tied.map(name).join(", ")}`);
  } else {
    add("**No verified fit**");
  }
  add(plain(decision.summary));
  if (explanation?.why) add(plain(explanation.why));
  if (explanation) {
    const tip = explanation.setup_tip;
    add(`- Setup tip: ${explanation.setup_tip_url ? link(tip, explanation.setup_tip_url) : plain(tip)}`);
  }
  if (decision.runner_up) {
    const cost = costCell(result(decision, decision.runner_up), findPlan(products, decision.runner_up).plan);
    add(`- Runner-up: ${name(decision.runner_up)}, ${cost.text} a month`);
  }
  for (const { sentence } of decision.open_needs ?? []) add(`- What would change it: ${plain(sentence)}`);
  if (decision.flip) add(`- What would change it: ${plain(decision.flip.sentence)}`);
  else if (decision.pick && Object.values(inputs.size.usage).some(({ low, high }) => low !== high)) {
    add("- What would change it: no number in its likely range does.");
  }

  add("## Inputs", `Size: ${plain(inputs.size.label)}`);
  add(
    table(
      ["Amount", "Used", "Likely range"],
      about.amounts.map((m) => {
        const { value, low, high } = inputs.size.usage[m];
        if (m === "active_hours" && neverSleeps(inputs)) {
          return [METRICS[m].name, amount(m, 730), "All month, as it must never sleep"];
        }
        if (m === "teams" && noTeams(inputs)) {
          return [METRICS[m].name, "Not used", "Counted only when teams are a must-have"];
        }
        const range = low === high ? "Set exactly" : `${number(low)} to ${number(high)}`;
        return [METRICS[m].name, amount(m, value), range];
      }),
    ),
  );
  add(
    table(
      ["Need", "Level", "Where it came from", "Why"],
      needs.map((n) => [
        plain(n.label) +
          (n.test.type === "budget" && n.level !== "unknown"
            ? `: ${money(n.test.max_usd_per_month)} a month`
            : ""),
        LEVELS[n.level],
        [SOURCES[n.source], ...n.evidence.map((e) => link(`${e.path}:${e.line}`, e.url))].join(", "),
        plain(n.why),
      ]),
    ),
  );
  if (inputs.uses.length) {
    const used = inputs.uses.map((id) => products.find((p) => p.id === id)?.name ?? id);
    add(`Already uses: ${used.map(plain).join(", ")}`);
  }

  add("## Every plan");
  add(
    table(
      ["Plan", "Result", "Monthly cost", ...needs.map((n) => plain(n.label)), ...metrics.map((m) => METRICS[m].name), "Prices checked"],
      decision.results.map((row) => {
        const { plan } = findPlan(products, row.plan_id);
        const old = oldPrice(row);
        const checked = plan.prices_checked_at ? day(plan.prices_checked_at) : "Never";
        return [
          name(row.plan_id),
          RESULTS[row.status],
          words(costCell(row, plan)),
          ...needs.map((n) => words(needCell(row, plan, n))),
          ...metrics.map((m) => words(amountCell(plan, m))),
          old ? `${checked}. ${old}` : checked,
        ];
      }),
    ),
  );
  const outOfRunning = decision.results.filter((r) => r.reasons.length);
  if (outOfRunning.length) {
    add("### Why some plans are out");
    add(outOfRunning.map((r) => `- ${name(r.plan_id)}: ${r.reasons.map(plain).join(" ")}`).join("\n"));
  }

  add("## Quotes");
  for (const row of decision.results) {
    const { plan } = findPlan(products, row.plan_id);
    const cells = [
      costCell(row, plan),
      ...needs.map((n) => needCell(row, plan, n)),
      ...metrics.map((m) => amountCell(plan, m)),
    ];
    const lines = cells
      .flatMap((c) => c.quotes)
      .concat(goodToKnow(plan))
      .map(({ about, evidence: e, price }) => {
        const where = `${link(webLink(e.url) ?? e.url, e.url)}, checked ${day(e.checked_at)}`;
        return `- ${plain(about)}: "${plain(e.quote)}"${price ? ` (${plain(price)})` : ""} from ${where}`;
      });
    const quotes = [...new Set(lines)].join("\n");
    add(`### ${name(row.plan_id)}`, quotes || "No quotes were found.");
  }

  if (report.stories?.length) {
    add("## What people say", "Links from outside. They never change the pick.");
    add(
      report.stories
        .map((s) => {
          const about = products.find((p) => p.id === s.product_id)?.name ?? s.product_id;
          const flag = s.has_referral ? ". **Has a referral link**" : "";
          return `- ${plain(about)}: ${link(s.title, s.url)}, ${STORY_SOURCES[s.source]}, ${day(s.published_at)}${flag}`;
        })
        .join("\n"),
    );
  }

  add(`Research for this report cost ${money(report.research_cost_usd)}. That is separate from the prices above.`);
  return out.join("\n\n") + "\n";
}
