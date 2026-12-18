-- Deal sites as tips (docs/DECISIONS.md 86): far places that Travel-Dealz or Fly4free reported cheap. World's sweeps ask for
-- them by name for a while; the items themselves are never sent.
CREATE TABLE tips (
    dest    char(3) NOT NULL REFERENCES airports (iata) ON DELETE CASCADE,
    link    text NOT NULL,
    source  text NOT NULL,
    title   text NOT NULL,
    seen_at timestamptz NOT NULL,
    PRIMARY KEY (dest, link)
);
CREATE INDEX tips_seen_idx ON tips (seen_at);
