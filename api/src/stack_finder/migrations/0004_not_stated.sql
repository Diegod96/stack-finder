-- Questions a tool's pages do not answer, so that a run does not pay to ask them again.
-- Asked again after 7 days, or when `pages` is not the same.
create table not_stated (
    product_id text not null,
    question jsonb not null,            -- FactAsk without its id
    pages text not null,                -- sha256 of the address and text of every page, in order
    note text not null,                 -- shown beside the unknown fact
    said_at timestamptz not null default now(),
    primary key (product_id, question, pages)
);
