# Login facts audit

This is the check from **before** the fixes. For the check after them, see [accuracy.md](../accuracy.md).

## Totals

| Facts | Right | Wrong | Wrongly unknown | Could not check |
|---|---|---|---|---|
| 167 | 155 | 12 | 0 | 0 |

Checked on 2026-12-24.

- Wrong facts marked verified: 12. The target was 0, so it is missed.
- Facts we show as unknown: 4. All four are right. The target of 0 wrongly unknown is met.
- Sound picks: 2 of 2, at side project size. The launch bill for next-shadcn-dashboard-starter is not sound (cause C).

Every price, limit and price band matches the vendor's page. The wrong rows are about what happens past a limit, and about company sign-in at Supabase.

## Causes and fixes

| Cause | Rows | What is wrong | What I would change |
|---|---|---|---|
| A | 9, 17, 26, 31, 36, 41, 46, 51 | For Auth0's paid plans we show "then it stops". Auth0 moves you up to the next size and bills that. Our own note on these rows says "Logins keep working", so the page contradicts itself. The run also says "This plan stops at 500 users." | Add a value for "moves up to the next size" to the past-limit choices in `shapes.py`, with its own words in `web/src/facts.ts` and `web/src/components/growth.tsx`. |
| B | 126, 133, 135, 137 | Our need is "SAML or OIDC". We read only Supabase's SAML row. Supabase also takes any OIDC provider: up to 3 on Free, no limit on Pro. | In `prices/lists/logins.toml`, use the custom providers page as the source, and drop "SAML only". |
| C | no row: it is a missing fact | Clerk's free teams stop at 100 active teams and 20 members each. That is only in a note, so no bill or limit check uses it. | Add a size for teams, and for members in a team. Until then, show the bill as unproven when teams are a must. |
| D | no row: these are missing plans | Our Auth0 list ends at 10,000 users for consumer apps and 1,000 for business apps. Auth0 sells Essentials up to 50,000 ($3,500 a month) and 20,000 ($3,800 a month). Launch size is 20,000 users, so no Auth0 paid plan can fit there. The Professional plans are missing too. | Add the missing sizes to `prices/lists/logins.toml`. |
| E | no row: AI text | Numbers come out as "50000.0" and "1000.0". | Format them in `ai/explain.py` before the AI sees them. |
| F | no row: stories | A failed story search looks the same as "no stories". | Say on the page that the stories did not load. |

Cause B is a judgement call. Supabase uses the name "Enterprise SSO" only for SAML. I count the rows as wrong because our label asks for SAML **or** OIDC. If the need is meant as SAML only, those four rows are right, the wrong count is 8, and the label should change instead.

## Problems

| ID | Tool and plans | Fact | Our value | Vendor's value | Quote | Link | Date | Result | Cause |
|---|---|---|---|---|---|---|---|---|---|
| 9 | Auth0: b2b-essentials-1000 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong | A: no value for "moves up a size" |
| 17 | Auth0: b2b-essentials-500 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong | A: no value for "moves up a size" |
| 26 | Auth0: essentials-1000 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong | A: no value for "moves up a size" |
| 31 | Auth0: essentials-10000 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong | A: no value for "moves up a size" |
| 36 | Auth0: essentials-2500 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong | A: no value for "moves up a size" |
| 41 | Auth0: essentials-500 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong | A: no value for "moves up a size" |
| 46 | Auth0: essentials-5000 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong | A: no value for "moves up a size" |
| 51 | Auth0: essentials-7500 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong | A: no value for "moves up a size" |
| 126 | Supabase Auth: free | `feature.enterprise_sso` | no | yes with OIDC (up to 3 providers), no with SAML | `Free plan projects can add up to 3 custom providers. Pro plan and above have unlimited custom providers.` | [page](https://supabase.com/docs/guides/auth/custom-oauth-providers) | 2026-12-24 | wrong | B: only the SAML row was read |
| 133 | Supabase Auth: free | `limit.sso_connections` | 0 | 3 custom providers (OAuth or OIDC), 0 with SAML | `Free plan projects can add up to 3 custom providers. Pro plan and above have unlimited custom providers.` | [page](https://supabase.com/docs/guides/auth/custom-oauth-providers) | 2026-12-24 | wrong | B: only the SAML row was read |
| 135 | Supabase Auth: free | `past.sso_connections` | stops | stops after 3 custom providers, not at 0 | `Free plan projects can add up to 3 custom providers. Pro plan and above have unlimited custom providers.` | [page](https://supabase.com/docs/guides/auth/custom-oauth-providers) | 2026-12-24 | wrong | B: only the SAML row was read |
| 137 | Supabase Auth: pro | `feature.enterprise_sso` | yes | yes, with SAML or OIDC. Our note says "SAML only" | `Custom OAuth/OIDC providers let you integrate any standards-compliant identity provider with Supabase Auth` | [page](https://supabase.com/docs/guides/auth/custom-oauth-providers) | 2026-12-24 | wrong | B: the note says SAML only |

### Notes shown to people

Every note was checked. These need a change, but the value beside them is right:

- **Row 110 (Google teams):** the note says Google's pages "do not say if a team can have roles". They do say how: you [set custom attributes for each tenant](https://cloud.google.com/identity-platform/docs/multi-tenancy-managing-tenants) and build roles from them. That is not a built-in feature, so unknown is fair, but the note should say "you build roles yourself", as the Supabase note does.
- **Row 57 (Auth0 Free social login):** the note says the price page has no limit. The page marks that line as subject to system limits, so the two pages do not truly conflict. The cap of two is right.
- **Row 61 (Auth0 Free past 25,000):** the note is true. It could add that staff replies conflict (see the questions below).

### Unknown rows: pages read

- **Row 61:** Auth0's price page, entity limits, manage subscriptions, monitor usage, billing policy, rate limits for free tenants, self-service terms, and five forum threads.
- **Row 110:** Google's price page, product comparison, multi-tenancy, managing tenants and custom claims.
- **Row 111:** Google's price page, product comparison, sign-in concepts and release notes; Firebase's sign-in overview and JavaScript release notes. Firebase's `web/passkeys` address is a 404.
- **Row 128:** Supabase's price page and its docs on roles, SAML and custom providers.

## Project needs

| Project | Need | We said | The code says | File and line (link at commit) | Result |
|---|---|---|---|---|---|
| notion-clone | Uses Clerk | yes | yes | [package.json:16](https://github.com/adityaphasu/notion-clone/blob/5b6fbd4013d8898fca674aa01ed668828d90f71a/package.json#L16) | right |
| notion-clone | Teams | unknown | each note belongs to one `userId`. "Not needed" would be fair too | [convex/schema.ts:7](https://github.com/adityaphasu/notion-clone/blob/5b6fbd4013d8898fca674aa01ed668828d90f71a/convex/schema.ts#L7) | right |
| notion-clone | Social login, passkeys, second step, company sign-in | unknown | the sign-in form is Clerk's own, so the choice is made in Clerk's dashboard and is not in the code | none | right |
| notion-clone | Budget | unknown | not stated | none | right |
| next-shadcn-dashboard-starter | Uses Clerk | yes | yes | [package.json:27](https://github.com/Kiranism/next-shadcn-dashboard-starter/blob/52ff8c144d8c169be7f9f1d242bd0caec0d05b2f/package.json#L27) | right |
| next-shadcn-dashboard-starter | Teams | must | the workspaces, billing and exclusive pages all use Clerk teams | [workspaces-view.tsx:4](https://github.com/Kiranism/next-shadcn-dashboard-starter/blob/52ff8c144d8c169be7f9f1d242bd0caec0d05b2f/src/app/dashboard/workspaces/workspaces-view.tsx#L4), [billing-view.tsx:5](https://github.com/Kiranism/next-shadcn-dashboard-starter/blob/52ff8c144d8c169be7f9f1d242bd0caec0d05b2f/src/app/dashboard/billing/billing-view.tsx#L5), [exclusive-view.tsx:5](https://github.com/Kiranism/next-shadcn-dashboard-starter/blob/52ff8c144d8c169be7f9f1d242bd0caec0d05b2f/src/app/dashboard/exclusive/exclusive-view.tsx#L5) | right |
| next-shadcn-dashboard-starter | Social login, company sign-in | unknown | no button in the code, but the README says it has "passwordless sign-in, social logins, and enterprise SSO" through Clerk's form | [README.md:93](https://github.com/Kiranism/next-shadcn-dashboard-starter/blob/52ff8c144d8c169be7f9f1d242bd0caec0d05b2f/README.md?plain=1#L93) | right, but the README hint was missed |
| next-shadcn-dashboard-starter | Passkeys, second step, budget | unknown | not stated | none | right |

**Missed needs**

- **Subscriptions through Clerk (next-shadcn-dashboard-starter).** The project sells team plans with Clerk Billing: see [docs/clerk_setup.md:38](https://github.com/Kiranism/next-shadcn-dashboard-starter/blob/52ff8c144d8c169be7f9f1d242bd0caec0d05b2f/docs/clerk_setup.md?plain=1#L38), and [exclusive-view.tsx:18](https://github.com/Kiranism/next-shadcn-dashboard-starter/blob/52ff8c144d8c169be7f9f1d242bd0caec0d05b2f/src/app/dashboard/exclusive/exclusive-view.tsx#L18), which opens a page only to the "pro" plan. We say "No plan that renews by itself was seen." This ties the project to Clerk more than the login code alone, and Clerk takes 0.7% of what is billed. Our run says it did not read 180 of 330 code files.
- **Convex (notion-clone).** Its database checks logins through Clerk ([convex/auth.config.js](https://github.com/adityaphasu/notion-clone/blob/5b6fbd4013d8898fca674aa01ed668828d90f71a/convex/auth.config.js)), so a change of login service touches the database setup too. The report does not say so.

## Picks

Both projects: Clerk Hobby is picked, WorkOS AuthKit is second, and "the project already uses it" decides.

| Size | Users a month | Clerk Hobby, by hand | WorkOS, by hand | Saved bills |
|---|---|---|---|---|
| Demo | 50 | $0 (free to 50,000) | $0 (free to 1,000,000) | $0 and $0 |
| Side project | 1,000 | $0 | $0 | $0 and $0 |
| Launch | 20,000 | $0 for users. Teams can add to it: see below | $0 | $0 and $0 |

No company sign-ins are counted at any size.

### notion-clone: sound

It already uses Clerk, needs no teams, and fits the free plan at all three sizes.

- **Setup tip:** true, and its link is right. It only repeats a limit, so it does not help with setup.
- **AI text:** true except "this project uses 1000.0". That is our guess at a size, not a fact about the project, and it is monthly users, not retained users.

### next-shadcn-dashboard-starter: sound as a side project, not proven at launch

Teams are a must here. Clerk's free teams allow 100 active teams with 20 members each, so 2,000 people at most.

- **Side project (1,000 users):** fits if teams have about 10 members or more on average. Smaller teams pass 100, and then the add-on costs $100 a month.
- **Launch (20,000 users in teams):** cannot fit. The add-on is needed: $100 a month, plus $1 for each active team from 101 to 1,000. With 500 teams of 40 that is $500 a month. We show $0 and no limit reached.
- **WorkOS** says "There is no limit to the number of organizations you can create", so it stays at $0. At launch it would be the cheaper one.
- **Setup tip:** true, and its link is right. The cap of 100 teams matters more and is not mentioned. Clerk also starts each team at [5 members at most](https://clerk.com/docs/guides/organizations/configure) until you raise it, which would make a better tip.
- **AI text:** true and useful.

The same gap hides Auth0 Essentials' limit of 10 teams. We say it fits this project.

### Flip sentence

"No amount we are unsure of changes it" is true for users: Clerk stays free from 200 to 10,000. It does not cover needs. If passkeys, a second step or company sign-in become a must, Clerk Hobby drops out and WorkOS wins at $0. The page should say that.

### Summary

True. It lists passkeys, a second step and company sign-in as "not offered", though nobody asked for them.

### Stories

- **Clerk:** two of the three are about Stack Auth, a rival. One of those two is also listed under Auth0.
- **Google:** the 2015 story links to Google's older sign-in tools, not this product.
- **Supabase:** "Supabase Beta" (2020) is only partly about logins.
- The others are about the right tool.

## Questions asked for this audit

1. **Missing stories.** A failed load, not a true "none". The notion-clone run shows no Google stories and the other run, 19 seconds later, shows three from 2015 to 2023. `stories/hn.py` logs the failure and leaves the tool out, and the page says nothing. I infer this from the saved runs and the code: I did not see the log. Stripe and Polar (keeper.sh) and Claude (sqlchat) show the same pattern.
2. **AI sentences.** No false vendor fact. The faults are the "1000.0" sentence, the weak tip for notion-clone and the missing team cap, all described above.
3. **"50000.0" and "1000.0".** `ai/explain.py` turns decimal numbers into text as they are, and the prompt tells the AI to copy numbers exactly. Send "50,000" and "1,000".
4. **Clerk's returning users.** A bill for 1,000 users is right as an upper limit. Clerk counts only people who come back a day or more after signing up, so the real count can only be lower.
5. **Auth0 Free teams "no".** Right. It has 5 teams, but `Role Management` is "Not available", and our need includes roles.
6. **Auth0 Essentials company sign-in "no".** Right for the consumer price. The table says "Not available". Okta's own connections are the one exception, and our note says so.
7. **Auth0 past a tier "stops".** Wrong. See cause A.
8. **Supabase passkeys "yes".** Right. Supabase says "Passkey support is experimental", and our note says so.
9. **Two social connections on Auth0 Free.** Right. "Free tenants only support a maximum of two social connections."
10. **Auth0 Free past 25,000 users.** Unknown is right. One staff reply says the tenant ["will be blocked"](https://community.auth0.com/t/methods-for-capping-monthly-active-users/197484) if it has no billing details. Another says a small excess ["will not lead to any instant blockage"](https://community.auth0.com/t/clarification-on-free-plan-mau-limit-immediate-hard-block-or-grace-period/198540).

## All facts

In a quote from a table, `row | cell` is the row's name and the cell for that plan. Cells between them are left out. "Stops" and "pay for more" are our `cutoff` and `pay_as_you_go`.

| ID | Tool and plans | Fact | Our value | Vendor's value | Quote | Link | Date | Result |
|---|---|---|---|---|---|---|---|---|
| 1 | Auth0: b2b-essentials-1000, b2b-essentials-500 | `feature.enterprise_sso` | yes | yes | `Enterprise Connections \| 3 + ADD-ON` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 2 | Auth0: b2b-essentials-1000, b2b-essentials-500, essentials-1000, essentials-10000, essentials-2500, essentials-500, essentials-5000, essentials-7500 | `feature.mfa` | yes | yes | `Pro MFA Factors \| Included` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 3 | Auth0: b2b-essentials-1000, b2b-essentials-500 | `feature.organizations` | yes | yes | `Organizations \| Unlimited**`<br>`Role Management \| Included` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 4 | Auth0: b2b-essentials-1000, b2b-essentials-500, essentials-1000, essentials-10000, essentials-2500, essentials-500, essentials-5000, essentials-7500, free | `feature.passkeys` | yes | yes | `Passkeys \| Included` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 5 | Auth0: b2b-essentials-1000, b2b-essentials-500, essentials-1000, essentials-10000, essentials-2500, essentials-500, essentials-5000, essentials-7500 | `feature.social_login` | yes | yes | `Social Connections \| Unlimited` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 6 | Auth0: b2b-essentials-1000 | `limit.monthly_users` | 1,000 | 1,000 | `1,000 \| $300` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 7 | Auth0: b2b-essentials-1000 | `limit.sso_connections` | 3 | 3 | `Essentials: 3 included. $100/month ($1,100/year) per additional connection (max 30 total)` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 8 | Auth0: b2b-essentials-1000 | `limit.sso_connections` | 30 | 30 | `Essentials: 3 included. $100/month ($1,100/year) per additional connection (max 30 total)` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 9 | Auth0: b2b-essentials-1000 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong |
| 10 | Auth0: b2b-essentials-1000 | `past.sso_connections` | pay for more | pay for more | `Essentials: 3 included. $100/month ($1,100/year) per additional connection (max 30 total)` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 11 | Auth0: b2b-essentials-1000 | `past.sso_connections` | stops | stops | `Essentials: 3 included. $100/month ($1,100/year) per additional connection (max 30 total)` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 12 | Auth0: b2b-essentials-1000 | `price.base` | $300 a month (B2B Essentials plan for 1,000 users) | $300 a month (B2B Essentials plan for 1,000 users) | `1,000 \| $300` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 13 | Auth0: b2b-essentials-1000 | `price.sso` | $100 each a month (Companies with their own sign-in, past 3) | $100 each a month (Companies with their own sign-in, past 3) | `Essentials: 3 included. $100/month ($1,100/year) per additional connection (max 30 total)` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 14 | Auth0: b2b-essentials-500 | `limit.monthly_users` | 500 | 500 | `500 \| $150` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 15 | Auth0: b2b-essentials-500 | `limit.sso_connections` | 3 | 3 | `Essentials: 3 included. $100/month ($1,100/year) per additional connection (max 30 total)` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 16 | Auth0: b2b-essentials-500 | `limit.sso_connections` | 30 | 30 | `Essentials: 3 included. $100/month ($1,100/year) per additional connection (max 30 total)` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 17 | Auth0: b2b-essentials-500 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong |
| 18 | Auth0: b2b-essentials-500 | `past.sso_connections` | pay for more | pay for more | `Essentials: 3 included. $100/month ($1,100/year) per additional connection (max 30 total)` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 19 | Auth0: b2b-essentials-500 | `past.sso_connections` | stops | stops | `Essentials: 3 included. $100/month ($1,100/year) per additional connection (max 30 total)` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 20 | Auth0: b2b-essentials-500 | `price.base` | $150 a month (B2B Essentials plan for 500 users) | $150 a month (B2B Essentials plan for 500 users) | `500 \| $150` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 21 | Auth0: b2b-essentials-500 | `price.sso` | $100 each a month (Companies with their own sign-in, past 3) | $100 each a month (Companies with their own sign-in, past 3) | `Essentials: 3 included. $100/month ($1,100/year) per additional connection (max 30 total)` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 22 | Auth0: essentials-1000, essentials-10000, essentials-2500, essentials-500, essentials-5000, essentials-7500 | `feature.enterprise_sso` | no | no | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 23 | Auth0: essentials-1000, essentials-10000, essentials-2500, essentials-500, essentials-5000, essentials-7500 | `feature.organizations` | yes | yes | `Organizations \| 10`<br>`Role Management \| Included` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 24 | Auth0: essentials-1000 | `limit.monthly_users` | 1,000 | 1,000 | `1,000 \| $70` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 25 | Auth0: essentials-1000 | `limit.sso_connections` | 0 | 0 | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 26 | Auth0: essentials-1000 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong |
| 27 | Auth0: essentials-1000 | `past.sso_connections` | stops | stops | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 28 | Auth0: essentials-1000 | `price.base` | $70 a month (Essentials plan for 1,000 users) | $70 a month (Essentials plan for 1,000 users) | `1,000 \| $70` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 29 | Auth0: essentials-10000 | `limit.monthly_users` | 10,000 | 10,000 | `10,000 \| $700` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 30 | Auth0: essentials-10000 | `limit.sso_connections` | 0 | 0 | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 31 | Auth0: essentials-10000 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong |
| 32 | Auth0: essentials-10000 | `past.sso_connections` | stops | stops | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 33 | Auth0: essentials-10000 | `price.base` | $700 a month (Essentials plan for 10,000 users) | $700 a month (Essentials plan for 10,000 users) | `10,000 \| $700` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 34 | Auth0: essentials-2500 | `limit.monthly_users` | 2,500 | 2,500 | `2,500 \| $175` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 35 | Auth0: essentials-2500 | `limit.sso_connections` | 0 | 0 | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 36 | Auth0: essentials-2500 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong |
| 37 | Auth0: essentials-2500 | `past.sso_connections` | stops | stops | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 38 | Auth0: essentials-2500 | `price.base` | $175 a month (Essentials plan for 2,500 users) | $175 a month (Essentials plan for 2,500 users) | `2,500 \| $175` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 39 | Auth0: essentials-500 | `limit.monthly_users` | 500 | 500 | `500 \| $35` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 40 | Auth0: essentials-500 | `limit.sso_connections` | 0 | 0 | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 41 | Auth0: essentials-500 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong |
| 42 | Auth0: essentials-500 | `past.sso_connections` | stops | stops | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 43 | Auth0: essentials-500 | `price.base` | $35 a month (Essentials plan for 500 users) | $35 a month (Essentials plan for 500 users) | `500 \| $35` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 44 | Auth0: essentials-5000 | `limit.monthly_users` | 5,000 | 5,000 | `5,000 \| $350` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 45 | Auth0: essentials-5000 | `limit.sso_connections` | 0 | 0 | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 46 | Auth0: essentials-5000 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong |
| 47 | Auth0: essentials-5000 | `past.sso_connections` | stops | stops | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 48 | Auth0: essentials-5000 | `price.base` | $350 a month (Essentials plan for 5,000 users) | $350 a month (Essentials plan for 5,000 users) | `5,000 \| $350` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 49 | Auth0: essentials-7500 | `limit.monthly_users` | 7,500 | 7,500 | `7,500 \| $525` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 50 | Auth0: essentials-7500 | `limit.sso_connections` | 0 | 0 | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 51 | Auth0: essentials-7500 | `past.monthly_users` | stops | moves up to the next size and its price | `Pricing is available only at the listed MAU tiers. If your usage falls between tiers, you are billed at the next tier up.` | [page](https://auth0.com/pricing) | 2026-12-24 | wrong |
| 52 | Auth0: essentials-7500 | `past.sso_connections` | stops | stops | `Enterprise Connections \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 53 | Auth0: essentials-7500 | `price.base` | $525 a month (Essentials plan for 7,500 users) | $525 a month (Essentials plan for 7,500 users) | `7,500 \| $525` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 54 | Auth0: free | `feature.enterprise_sso` | yes | yes | `1 Enterprise Connection (NEW)` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 55 | Auth0: free | `feature.mfa` | no | no | `Pro MFA Factors \| Not available`<br>`Enterprise MFA Factors \| Not available` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 56 | Auth0: free | `feature.organizations` | no | no | `Role Management \| Not available`<br>`Organizations \| 5` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 57 | Auth0: free | `feature.social_login` | yes | yes | `Unlimited Social Connections`<br>`Free tenants only support a maximum of two social connections.` | [page](https://auth0.com/pricing), [page](https://auth0.com/docs/troubleshoot/customer-support/operational-policies/entity-limit-policy) | 2026-12-24 | right |
| 58 | Auth0: free | `first_paid_price` | $35 a month | $35 a month | `Essentials — from $35/month` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 59 | Auth0: free | `limit.monthly_users` | 25,000 | 25,000 | `Up to 25,000 monthly active users` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 60 | Auth0: free | `limit.sso_connections` | 1 | 1 | `1 Enterprise Connection (NEW)` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 61 | Auth0: free | `past.monthly_users` | unknown | not stated in the docs, terms or price page. Forum replies from staff conflict | `The official expected course of action does not seem to be documented for such cases` | [page](https://community.auth0.com/t/clarification-on-free-plan-mau-limit-immediate-hard-block-or-grace-period/198540) | 2026-12-24 | right |
| 62 | Auth0: free | `past.sso_connections` | stops | stops | `Enterprise Connections \| 1`<br>`ADD-ON = available as paid add-on` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 63 | Auth0: free | `price.base` | $0 a month (Free plan) | $0 a month (Free plan) | `Free — $0/month` | [page](https://auth0.com/pricing) | 2026-12-24 | right |
| 64 | Clerk: hobby | `feature.enterprise_sso` | no | no | `Enterprise single sign-on with SAML, OIDC, or EASIE. Connections can be linked to Organizations. \| No` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 65 | Clerk: hobby | `feature.mfa` | no | no | `Allow users to enable multifactor authentication with authenticator applications, SMS codes, and backup codes. \| No` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 66 | Clerk: hobby, pro | `feature.organizations` | yes | yes | `100 MRO included per app`<br>`Included (Free in all plans):`<br>`Includes Admin & Member roles` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 67 | Clerk: hobby | `feature.passkeys` | no | no | `Authenticate with any form of passkeys. \| No` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 68 | Clerk: hobby | `feature.social_login` | yes | yes | `Let users sign in with social providers like Google, GitHub, or Facebook. \| Up to 3` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 69 | Clerk: hobby | `first_paid_price` | $25 a month | $25 a month | `Pro — $25/mo ($20/mo billed annually)` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 70 | Clerk: hobby | `limit.monthly_users` | 50,000 | 50,000 | `50,000 MRU limit per app` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 71 | Clerk: hobby | `limit.sso_connections` | 0 | 0 | `Enterprise single sign-on with SAML, OIDC, or EASIE. Connections can be linked to Organizations. \| No` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 72 | Clerk: hobby | `past.monthly_users` | stops | stops | `Once you exceed 50,000 monthly retained users you will be required to upgrade to the Pro plan.` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 73 | Clerk: hobby | `past.sso_connections` | stops | stops | `Production use requires the Pro or Business plan, which includes one SSO connection per app.` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 74 | Clerk: hobby | `price.base` | $0 a month (Hobby plan) | $0 a month (Hobby plan) | `Base price $0` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 75 | Clerk: pro | `above.sso-101` | 100 (Companies with their own sign-in, 101 to 250) | 100 (Companies with their own sign-in, 101 to 250) | `101 - 250` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 76 | Clerk: pro | `above.sso-16` | 15 (Companies with their own sign-in, 16 to 100) | 15 (Companies with their own sign-in, 16 to 100) | `16 - 100` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 77 | Clerk: pro | `above.sso-2` | 1 (Companies with their own sign-in, 2 to 15) | 1 (Companies with their own sign-in, 2 to 15) | `2 - 15` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 78 | Clerk: pro | `above.users-100k` | 100,000 (Users, 100,001 to 1 million) | 100,000 (Users, 100,001 to 1 million) | `100,001 - 1,000,000` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 79 | Clerk: pro | `above.users-10m` | 10,000,000 (Users past 10 million) | 10,000,000 (Users past 10 million) | `10,000,001+` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 80 | Clerk: pro | `above.users-1m` | 1,000,000 (Users, 1 million to 10 million) | 1,000,000 (Users, 1 million to 10 million) | `1,000,001 - 10,000,000` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 81 | Clerk: pro | `above.users-50k` | 50,000 (Users, 50,001 to 100,000) | 50,000 (Users, 50,001 to 100,000) | `50,001 - 100,000` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 82 | Clerk: pro | `feature.enterprise_sso` | yes | yes | `Enterprise single sign-on with SAML, OIDC, or EASIE. Connections can be linked to Organizations. \| 1 connection included per app` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 83 | Clerk: pro | `feature.mfa` | yes | yes | `Allow users to enable multifactor authentication with authenticator applications, SMS codes, and backup codes. \| Yes` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 84 | Clerk: pro | `feature.passkeys` | yes | yes | `Authenticate with any form of passkeys. \| Yes` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 85 | Clerk: pro | `feature.social_login` | yes | yes | `Let users sign in with social providers like Google, GitHub, or Facebook. \| Unlimited` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 86 | Clerk: pro | `limit.monthly_users` | 50,000 | 50,000 | `50,000 MRU included per app (Additional $0.02/mo each; volume discounts available)` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 87 | Clerk: pro | `limit.sso_connections` | 1 | 1 | `1 SSO connection included (Additional $75/mo each; volume discounts available)` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 88 | Clerk: pro | `past.monthly_users` | pay for more | pay for more | `50,000 MRU included per app (Additional $0.02/mo each; volume discounts available)` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 89 | Clerk: pro | `past.sso_connections` | pay for more | pay for more | `1 SSO connection included (Additional $75/mo each; volume discounts available)` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 90 | Clerk: pro | `price.base` | $25 a month (Pro plan) | $25 a month (Pro plan) | `Base price \| $25/mo, $20/mo billed annually` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 91 | Clerk: pro | `price.sso-101` | $48 each a month (Companies with their own sign-in, 101 to 250) | $48 each a month (Companies with their own sign-in, 101 to 250) | `101 - 250 \| $48/mo each` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 92 | Clerk: pro | `price.sso-16` | $60 each a month (Companies with their own sign-in, 16 to 100) | $60 each a month (Companies with their own sign-in, 16 to 100) | `16 - 100 \| $60/mo each` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 93 | Clerk: pro | `price.sso-2` | $75 each a month (Companies with their own sign-in, 2 to 15) | $75 each a month (Companies with their own sign-in, 2 to 15) | `2 - 15 \| $75/mo each` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 94 | Clerk: pro | `price.users-100k` | $0.018 each a month (Users, 100,001 to 1 million) | $0.018 each a month (Users, 100,001 to 1 million) | `100,001 - 1,000,000 \| $0.018/mo each` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 95 | Clerk: pro | `price.users-10m` | $0.012 each a month (Users past 10 million) | $0.012 each a month (Users past 10 million) | `10,000,001+ \| $0.012/mo each` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 96 | Clerk: pro | `price.users-1m` | $0.015 each a month (Users, 1 million to 10 million) | $0.015 each a month (Users, 1 million to 10 million) | `1,000,001 - 10,000,000 \| $0.015/mo each` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 97 | Clerk: pro | `price.users-50k` | $0.02 each a month (Users, 50,001 to 100,000) | $0.02 each a month (Users, 50,001 to 100,000) | `50,001 - 100,000 \| $0.02/mo each` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 98 | Clerk: pro | `up_to.sso-101` | 250 (Companies with their own sign-in, 101 to 250) | 250 (Companies with their own sign-in, 101 to 250) | `101 - 250` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 99 | Clerk: pro | `up_to.sso-16` | 100 (Companies with their own sign-in, 16 to 100) | 100 (Companies with their own sign-in, 16 to 100) | `16 - 100` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 100 | Clerk: pro | `up_to.sso-2` | 15 (Companies with their own sign-in, 2 to 15) | 15 (Companies with their own sign-in, 2 to 15) | `2 - 15` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 101 | Clerk: pro | `up_to.users-100k` | 1,000,000 (Users, 100,001 to 1 million) | 1,000,000 (Users, 100,001 to 1 million) | `100,001 - 1,000,000` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 102 | Clerk: pro | `up_to.users-1m` | 10,000,000 (Users, 1 million to 10 million) | 10,000,000 (Users, 1 million to 10 million) | `1,000,001 - 10,000,000` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 103 | Clerk: pro | `up_to.users-50k` | 100,000 (Users, 50,001 to 100,000) | 100,000 (Users, 50,001 to 100,000) | `50,001 - 100,000` | [page](https://clerk.com/pricing) | 2026-12-24 | right |
| 104 | Google Identity Platform: pay-as-you-go | `above.users-100k` | 100,000 (Users, 100,000 to 1 million) | 100,000 (Users, 100,000 to 1 million) | `100,000 count to 1,000,000 count` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 105 | Google Identity Platform: pay-as-you-go | `above.users-10m` | 10,000,000 (Users past 10 million) | 10,000,000 (Users past 10 million) | `10,000,000 count and above` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 106 | Google Identity Platform: pay-as-you-go | `above.users-1m` | 1,000,000 (Users, 1 million to 10 million) | 1,000,000 (Users, 1 million to 10 million) | `1,000,000 count to 10,000,000 count` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 107 | Google Identity Platform: pay-as-you-go | `above.users-50k` | 50,000 (Users, 50,000 to 100,000) | 50,000 (Users, 50,000 to 100,000) | `50,000 count to 100,000 count` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 108 | Google Identity Platform: pay-as-you-go | `feature.enterprise_sso` | yes | yes | `Sign in with SAML \| Yes \| No` | [page](https://cloud.google.com/identity-platform/docs/product-comparison) | 2026-12-24 | right |
| 109 | Google Identity Platform: pay-as-you-go | `feature.mfa` | yes | yes | `Multi-factor authentication \| Yes \| No` | [page](https://cloud.google.com/identity-platform/docs/product-comparison) | 2026-12-24 | right |
| 110 | Google Identity Platform: pay-as-you-go | `feature.organizations` | unknown | separate groups of users, with roles you build yourself | `implement various access control strategies, such as role-based access control` | [page](https://cloud.google.com/identity-platform/docs/multi-tenancy-managing-tenants) | 2026-12-24 | right |
| 111 | Google Identity Platform: pay-as-you-go | `feature.passkeys` | unknown | not stated. The lists of sign-in methods leave passkeys out | `The SDK provides methods that allow users to sign in with their Google, Facebook, Twitter, and GitHub accounts.` | [page](https://cloud.google.com/identity-platform/docs/concepts-authentication) | 2026-12-24 | right |
| 112 | Google Identity Platform: pay-as-you-go | `feature.social_login` | yes | yes | `The SDK provides methods that allow users to sign in with their Google, Facebook, Twitter, and GitHub accounts.` | [page](https://cloud.google.com/identity-platform/docs/concepts-authentication) | 2026-12-24 | right |
| 113 | Google Identity Platform: pay-as-you-go | `limit.monthly_users` | 50,000 | 50,000 | `0 count to 50,000 count $0.00 (Free)` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 114 | Google Identity Platform: pay-as-you-go | `limit.sso_users` | 50 | 50 | `0 count to 50 count $0.00 (Free)` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 115 | Google Identity Platform: pay-as-you-go | `past.monthly_users` | pay for more | pay for more | `50,000 count to 100,000 count $0.0055 / 1 count, per 1 month / account` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 116 | Google Identity Platform: pay-as-you-go | `past.sso_users` | pay for more | pay for more | `50 count and above $0.015 / 1 count, per 1 month / project` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 117 | Google Identity Platform: pay-as-you-go | `price.sso` | $0 each a month (Companies with their own sign-in) | $0 each a month (Companies with their own sign-in) | `Identity Platform charges per Monthly Active User (MAU) for most sign-in methods.`<br>`OpenID Connect (OIDC) Security Assertion Markup Language (SAML) \| \| Price per MAU ($) \|` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 118 | Google Identity Platform: pay-as-you-go | `price.sso-users` | $0.015 each a month (People signing in through a company, past 50) | $0.015 each a month (People signing in through a company, past 50) | `50 count and above $0.015 / 1 count, per 1 month / project` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 119 | Google Identity Platform: pay-as-you-go | `price.users-100k` | $0.0046 each a month (Users, 100,000 to 1 million) | $0.0046 each a month (Users, 100,000 to 1 million) | `100,000 count to 1,000,000 count $0.0046 / 1 count, per 1 month / account` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 120 | Google Identity Platform: pay-as-you-go | `price.users-10m` | $0.0025 each a month (Users past 10 million) | $0.0025 each a month (Users past 10 million) | `10,000,000 count and above $0.0025 / 1 count, per 1 month / account` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 121 | Google Identity Platform: pay-as-you-go | `price.users-1m` | $0.0032 each a month (Users, 1 million to 10 million) | $0.0032 each a month (Users, 1 million to 10 million) | `1,000,000 count to 10,000,000 count $0.0032 / 1 count, per 1 month / account` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 122 | Google Identity Platform: pay-as-you-go | `price.users-50k` | $0.0055 each a month (Users, 50,000 to 100,000) | $0.0055 each a month (Users, 50,000 to 100,000) | `50,000 count to 100,000 count $0.0055 / 1 count, per 1 month / account` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 123 | Google Identity Platform: pay-as-you-go | `up_to.users-100k` | 1,000,000 (Users, 100,000 to 1 million) | 1,000,000 (Users, 100,000 to 1 million) | `100,000 count to 1,000,000 count` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 124 | Google Identity Platform: pay-as-you-go | `up_to.users-1m` | 10,000,000 (Users, 1 million to 10 million) | 10,000,000 (Users, 1 million to 10 million) | `1,000,000 count to 10,000,000 count` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 125 | Google Identity Platform: pay-as-you-go | `up_to.users-50k` | 100,000 (Users, 50,000 to 100,000) | 100,000 (Users, 50,000 to 100,000) | `50,000 count to 100,000 count` | [page](https://cloud.google.com/identity-platform/pricing) | 2026-12-24 | right |
| 126 | Supabase Auth: free | `feature.enterprise_sso` | no | yes with OIDC (up to 3 providers), no with SAML | `Free plan projects can add up to 3 custom providers. Pro plan and above have unlimited custom providers.` | [page](https://supabase.com/docs/guides/auth/custom-oauth-providers) | 2026-12-24 | wrong |
| 127 | Supabase Auth: free | `feature.mfa` | yes | yes | `Basic Multi-Factor Auth \| Included in free` | [page](https://supabase.com/pricing) | 2026-12-24 | right |
| 128 | Supabase Auth: free, pro | `feature.organizations` | unknown | no built-in teams stated. Roles are something you build | none | [page](https://supabase.com/docs/guides/api/custom-claims-and-role-based-access-control-rbac) | 2026-12-24 | right |
| 129 | Supabase Auth: free, pro | `feature.passkeys` | yes | yes | `Allow users to sign in with passkeys (WebAuthn)` | [page](https://supabase.com/docs/guides/auth/passkeys) | 2026-12-24 | right |
| 130 | Supabase Auth: free | `feature.social_login` | yes | yes | `Social OAuth providers \| Included in free` | [page](https://supabase.com/pricing) | 2026-12-24 | right |
| 131 | Supabase Auth: free | `first_paid_price` | $25 a month | $25 a month | `For production applications with the power to scale. From $25 / month` | [page](https://supabase.com/pricing) | 2026-12-24 | right |
| 132 | Supabase Auth: free | `limit.monthly_users` | 50,000 | 50,000 | `50,000 monthly active users` | [page](https://supabase.com/pricing) | 2026-12-24 | right |
| 133 | Supabase Auth: free | `limit.sso_connections` | 0 | 3 custom providers (OAuth or OIDC), 0 with SAML | `Free plan projects can add up to 3 custom providers. Pro plan and above have unlimited custom providers.` | [page](https://supabase.com/docs/guides/auth/custom-oauth-providers) | 2026-12-24 | wrong |
| 134 | Supabase Auth: free | `past.monthly_users` | stops | stops | `You will be notified when you exceed the Free Plan quota. It is important to take action at this point. If you continue to exceed the limits, service restrictions will apply.` | [page](https://supabase.com/docs/guides/platform/billing-faq) | 2026-12-24 | right |
| 135 | Supabase Auth: free | `past.sso_connections` | stops | stops after 3 custom providers, not at 0 | `Free plan projects can add up to 3 custom providers. Pro plan and above have unlimited custom providers.` | [page](https://supabase.com/docs/guides/auth/custom-oauth-providers) | 2026-12-24 | wrong |
| 136 | Supabase Auth: free | `price.base` | $0 a month (Supabase Free plan) | $0 a month (Supabase Free plan) | `Perfect for passion projects & simple websites. $0 / month` | [page](https://supabase.com/pricing) | 2026-12-24 | right |
| 137 | Supabase Auth: pro | `feature.enterprise_sso` | yes | yes, with SAML or OIDC. Our note says "SAML only" | `Custom OAuth/OIDC providers let you integrate any standards-compliant identity provider with Supabase Auth` | [page](https://supabase.com/docs/guides/auth/custom-oauth-providers) | 2026-12-24 | wrong |
| 138 | Supabase Auth: pro | `feature.mfa` | yes | yes | `Basic Multi-Factor AuthAbout Basic Multi-Factor Auth \| Included in` | [page](https://supabase.com/pricing) | 2026-12-24 | right |
| 139 | Supabase Auth: pro | `feature.social_login` | yes | yes | `Social OAuth providers \| Included in` | [page](https://supabase.com/pricing) | 2026-12-24 | right |
| 140 | Supabase Auth: pro | `limit.monthly_users` | 100,000 | 100,000 | `100,000 monthly active users then $0.00325 per MAU` | [page](https://supabase.com/pricing) | 2026-12-24 | right |
| 141 | Supabase Auth: pro | `limit.sso_users` | 50 | 50 | `\| Pro \| 50 \| $0.015 per SSO MAU \|` | [page](https://supabase.com/docs/guides/platform/manage-your-usage/monthly-active-users-sso) | 2026-12-24 | right |
| 142 | Supabase Auth: pro | `past.monthly_users` | pay for more | pay for more | `100,000 monthly active users then $0.00325 per MAU` | [page](https://supabase.com/pricing) | 2026-12-24 | right |
| 143 | Supabase Auth: pro | `past.sso_users` | pay for more | pay for more | `If you are on a paid plan and have Spend Cap disabled or your organization is on Team Plan or above, you will pay for any overages.` | [page](https://supabase.com/docs/guides/platform/manage-your-usage/monthly-active-users-sso) | 2026-12-24 | right |
| 144 | Supabase Auth: pro | `price.base` | $25 a month (Supabase Pro plan) | $25 a month (Supabase Pro plan) | `For production applications with the power to scale. From $25 / month` | [page](https://supabase.com/pricing) | 2026-12-24 | right |
| 145 | Supabase Auth: pro | `price.sso` | $0 each a month (Companies with their own sign-in) | $0 each a month (Companies with their own sign-in) | `You are charged by SSO MAU.` | [page](https://supabase.com/docs/guides/platform/manage-your-usage/monthly-active-users-sso) | 2026-12-24 | right |
| 146 | Supabase Auth: pro | `price.sso-users` | $0.015 each a month (People signing in through a company, past 50) | $0.015 each a month (People signing in through a company, past 50) | `\| Pro \| 50 \| $0.015 per SSO MAU \|` | [page](https://supabase.com/docs/guides/platform/manage-your-usage/monthly-active-users-sso) | 2026-12-24 | right |
| 147 | Supabase Auth: pro | `price.users` | $0.00325 each a month (Users past 100,000) | $0.00325 each a month (Users past 100,000) | `100,000 monthly active users then $0.00325 per MAU` | [page](https://supabase.com/pricing) | 2026-12-24 | right |
| 148 | WorkOS AuthKit: pay-as-you-go | `above.sso-16` | 15 (Companies with their own sign-in, 16 to 30) | 15 (Companies with their own sign-in, 16 to 30) | `16–30` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 149 | WorkOS AuthKit: pay-as-you-go | `above.sso-31` | 30 (Companies with their own sign-in, 31 to 50) | 30 (Companies with their own sign-in, 31 to 50) | `31–50` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 150 | WorkOS AuthKit: pay-as-you-go | `above.sso-51` | 50 (Companies with their own sign-in, 51 to 100) | 50 (Companies with their own sign-in, 51 to 100) | `51–100` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 151 | WorkOS AuthKit: pay-as-you-go | `feature.enterprise_sso` | yes | yes | `AuthKit includes email + password, social login, passkeys, MFA, magic auth, and enterprise SSO` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 152 | WorkOS AuthKit: pay-as-you-go | `feature.mfa` | yes | yes | `AuthKit includes email + password, social login, passkeys, MFA, magic auth, and enterprise SSO` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 153 | WorkOS AuthKit: pay-as-you-go | `feature.organizations` | yes | yes | `An organization contains users as members.`<br>`organizations can define their own custom roles, which are assignable only within the context of the organization.` | [page](https://workos.com/docs/authkit/users-organizations) | 2026-12-24 | right |
| 154 | WorkOS AuthKit: pay-as-you-go | `feature.passkeys` | yes | yes | `AuthKit includes email + password, social login, passkeys, MFA, magic auth, and enterprise SSO` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 155 | WorkOS AuthKit: pay-as-you-go | `feature.social_login` | yes | yes | `AuthKit includes email + password, social login, passkeys, MFA, magic auth, and enterprise SSO` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 156 | WorkOS AuthKit: pay-as-you-go | `limit.monthly_users` | 1,000,000 | 1,000,000 | `First 1M MAUs \| Free` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 157 | WorkOS AuthKit: pay-as-you-go | `past.monthly_users` | pay for more | pay for more | `Each additional 1M MAUs \| $2,500/mo` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 158 | WorkOS AuthKit: pay-as-you-go | `price.sso-1` | $125 each a month (Companies with their own sign-in, 1 to 15) | $125 each a month (Companies with their own sign-in, 1 to 15) | `1–15 \| $125/ea` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 159 | WorkOS AuthKit: pay-as-you-go | `price.sso-16` | $100 each a month (Companies with their own sign-in, 16 to 30) | $100 each a month (Companies with their own sign-in, 16 to 30) | `16–30 \| $100/ea` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 160 | WorkOS AuthKit: pay-as-you-go | `price.sso-31` | $80 each a month (Companies with their own sign-in, 31 to 50) | $80 each a month (Companies with their own sign-in, 31 to 50) | `31–50 \| $80/ea` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 161 | WorkOS AuthKit: pay-as-you-go | `price.sso-51` | $65 each a month (Companies with their own sign-in, 51 to 100) | $65 each a month (Companies with their own sign-in, 51 to 100) | `51–100 \| $65/ea` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 162 | WorkOS AuthKit: pay-as-you-go | `price.users` | $2,500 each a month (Users past 1 million, for each million) | $2,500 each a month (Users past 1 million, for each million) | `Each additional 1M MAUs \| $2,500/mo` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 163 | WorkOS AuthKit: pay-as-you-go | `sold_in.users` | blocks of 1,000,000 (Users past 1 million, for each million) | blocks of 1,000,000 (Users past 1 million, for each million) | `Each additional 1M MAUs` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 164 | WorkOS AuthKit: pay-as-you-go | `up_to.sso-1` | 15 (Companies with their own sign-in, 1 to 15) | 15 (Companies with their own sign-in, 1 to 15) | `1–15` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 165 | WorkOS AuthKit: pay-as-you-go | `up_to.sso-16` | 30 (Companies with their own sign-in, 16 to 30) | 30 (Companies with their own sign-in, 16 to 30) | `16–30` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 166 | WorkOS AuthKit: pay-as-you-go | `up_to.sso-31` | 50 (Companies with their own sign-in, 31 to 50) | 50 (Companies with their own sign-in, 31 to 50) | `31–50` | [page](https://workos.com/pricing) | 2026-12-24 | right |
| 167 | WorkOS AuthKit: pay-as-you-go | `up_to.sso-51` | 100 (Companies with their own sign-in, 51 to 100) | 100 (Companies with their own sign-in, 51 to 100) | `51–100` | [page](https://workos.com/pricing) | 2026-12-24 | right |
