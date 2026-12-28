"""Postgres helpers for filtering leads on the server (core/leadquery.py).

The page's filters (index.html: cRule, matches) read lead JSON the JavaScript way: String(x), +x, new Date(x).
These functions copy those rules so the server picks the same leads. They never raise: odd values count as
empty, as they do in the page. The trigram indexes make "contains" searches fast on large lists.
"""
from django.db import migrations

FUNCS = r"""
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- JavaScript String(x ?? ""). Plain SQL with a fast path for text and numbers, so Postgres can inline it.
CREATE OR REPLACE FUNCTION crm_txt_slow(v jsonb) RETURNS text LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE AS $f$
BEGIN
  IF jsonb_typeof(v) = 'array' THEN
    RETURN coalesce((SELECT string_agg(crm_txt(e), ',' ORDER BY i) FROM jsonb_array_elements(v) WITH ORDINALITY x(e, i)), '');
  END IF;
  IF jsonb_typeof(v) = 'object' THEN RETURN '[object Object]'; END IF;
  RETURN '';
END $f$;
CREATE OR REPLACE FUNCTION crm_txt(v jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $f$
  SELECT CASE WHEN jsonb_typeof(v) = 'string' THEN v #>> '{}'
              WHEN jsonb_typeof(v) = 'number' THEN trim_scale((v #>> '{}')::numeric)::text
              WHEN jsonb_typeof(v) = 'boolean' THEN v #>> '{}'
              WHEN jsonb_typeof(v) IN ('array', 'object') THEN crm_txt_slow(v)
              ELSE '' END
$f$;

-- JavaScript truthiness
CREATE OR REPLACE FUNCTION crm_truthy(v jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $f$
  SELECT CASE jsonb_typeof(v)
    WHEN 'string' THEN (v #>> '{}') <> ''
    WHEN 'number' THEN (v #>> '{}')::numeric <> 0
    WHEN 'boolean' THEN v = 'true'::jsonb
    WHEN 'array' THEN true WHEN 'object' THEN true
    ELSE false END
$f$;

-- JavaScript +x (NULL where JavaScript gives NaN)
CREATE OR REPLACE FUNCTION crm_num_slow(v jsonb) RETURNS float8 LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE AS $f$
DECLARE t text := jsonb_typeof(v); s text;
BEGIN
  IF v IS NULL OR t = 'null' THEN RETURN 0; END IF;
  IF t = 'number' THEN RETURN (v #>> '{}')::float8; END IF;
  IF t = 'boolean' THEN RETURN CASE WHEN v = 'true'::jsonb THEN 1 ELSE 0 END; END IF;
  IF t = 'array' THEN
    IF jsonb_array_length(v) = 0 THEN RETURN 0; END IF;
    IF jsonb_array_length(v) = 1 THEN RETURN crm_num_slow(to_jsonb(crm_txt(v))); END IF;
    RETURN NULL;
  END IF;
  IF t = 'string' THEN
    s := btrim(v #>> '{}', E' \t\n\r\f\v');
    IF s = '' THEN RETURN 0; END IF;
    IF s ~ '^[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]{1,3})?$' THEN RETURN s::float8; END IF;
    IF s ~ '^0[xX][0-9a-fA-F]{1,12}$' THEN RETURN ('x' || lpad(substr(s, 3), 16, '0'))::bit(64)::bigint; END IF;
    RETURN NULL;
  END IF;
  RETURN NULL;
END $f$;

CREATE OR REPLACE FUNCTION crm_num(v jsonb) RETURNS float8 LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $f$
  SELECT CASE WHEN v IS NULL OR jsonb_typeof(v) = 'null' THEN 0::float8
              WHEN jsonb_typeof(v) = 'number' THEN (v #>> '{}')::float8
              WHEN jsonb_typeof(v) = 'string' AND (v #>> '{}') ~ '^-?\d{1,15}(\.\d{1,15})?$' THEN (v #>> '{}')::float8
              ELSE crm_num_slow(v) END
$f$;

-- the page's ms(x): a number as is, yyyy-mm-dd as local midnight, other date text the way browsers read it, else 0
CREATE OR REPLACE FUNCTION crm_ms_slow(s0 text, tz text) RETURNS float8 LANGUAGE plpgsql STABLE PARALLEL SAFE AS $f$
DECLARE s text; m text[]; y int; mo int; d int; hh int := 0; mi int := 0; ss float8 := 0;
        ts timestamp; z text;
BEGIN
  s := btrim(s0);
  IF s = '' THEN RETURN 0; END IF;
  m := regexp_match(s, '^(\d{4})-(\d\d)-(\d\d)(?:[T ](\d\d):(\d\d)(?::(\d\d(?:\.\d+)?))?)?\s*(Z|[+-]\d\d:?\d\d)?$');
  IF m IS NOT NULL THEN
    y := m[1]::int; mo := m[2]::int; d := m[3]::int; z := m[7];
    IF m[4] IS NOT NULL THEN hh := m[4]::int; mi := m[5]::int; ss := coalesce(m[6]::float8, 0); END IF;
    IF mo < 1 OR mo > 12 OR d < 1 OR d > 31 OR hh > 24 OR mi > 59 OR ss >= 60 THEN RETURN 0; END IF;
    ts := make_timestamp(y, mo, 1, 0, 0, 0) + make_interval(days => d - 1, hours => hh, mins => mi, secs => ss);
    IF z IS NULL THEN RETURN extract(epoch FROM ts AT TIME ZONE tz) * 1000; END IF;
    IF z = 'Z' THEN RETURN extract(epoch FROM ts AT TIME ZONE 'UTC') * 1000; END IF;
    z := replace(z, ':', '');
    RETURN (extract(epoch FROM ts AT TIME ZONE 'UTC')
            - (CASE WHEN left(z, 1) = '-' THEN -1 ELSE 1 END) * (substr(z, 2, 2)::int * 3600 + substr(z, 4, 2)::int * 60)) * 1000;
  END IF;
  m := regexp_match(s, '^(\d{1,2})/(\d{1,2})/(\d{4})$');
  IF m IS NOT NULL THEN
    mo := m[1]::int; d := m[2]::int; y := m[3]::int;
    IF mo < 1 OR mo > 12 OR d < 1 OR d > 31 THEN RETURN 0; END IF;
    RETURN extract(epoch FROM (make_timestamp(y, mo, 1, 0, 0, 0) + make_interval(days => d - 1)) AT TIME ZONE tz) * 1000;
  END IF;
  m := regexp_match(s, '^(\d{4})(?:-(\d\d))?$');
  IF m IS NOT NULL THEN
    mo := coalesce(m[2]::int, 1);
    IF mo < 1 OR mo > 12 THEN RETURN 0; END IF;
    RETURN extract(epoch FROM make_timestamp(m[1]::int, mo, 1, 0, 0, 0) AT TIME ZONE 'UTC') * 1000;
  END IF;
  RETURN 0;
END $f$;

-- (dates are STABLE, not IMMUTABLE: reading date text depends on settings, and Postgres only inlines a function
-- whose body is as steady as it claims, which makes these much quicker)
-- quick paths for the usual date text (yyyy-mm-dd, and ISO times as browsers write them); the rest is read slowly
CREATE OR REPLACE FUNCTION crm_ms_text(s text, tz text) RETURNS float8 LANGUAGE sql STABLE PARALLEL SAFE AS $f$
  SELECT CASE
    WHEN s ~ '^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$'
      THEN extract(epoch FROM ((left(s, 7) || '-01')::timestamp + (right(s, 2)::int - 1) * interval '1 day') AT TIME ZONE tz) * 1000
    WHEN s ~ '^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|1\d|2[0-8])[T ]([01]\d|2[0-3]):[0-5]\d(:[0-5]\d(\.\d{1,6})?)?$'
      THEN extract(epoch FROM s::timestamp AT TIME ZONE tz) * 1000
    WHEN s ~ '^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|1\d|2[0-8])[T ]([01]\d|2[0-3]):[0-5]\d(:[0-5]\d(\.\d{1,6})?)?(Z|[+-]\d\d:\d\d)$'
      THEN extract(epoch FROM s::timestamptz) * 1000
    WHEN s ~ '^\d{1,2}/\d{1,2}/\d{4}$' THEN CASE   -- inside THEN, so the numbers are only read once the shape is right
      WHEN split_part(s, '/', 1)::int BETWEEN 1 AND 12 AND split_part(s, '/', 2)::int BETWEEN 1 AND 31
      THEN extract(epoch FROM (make_timestamp(split_part(s, '/', 3)::int, split_part(s, '/', 1)::int, 1, 0, 0, 0)
                               + (split_part(s, '/', 2)::int - 1) * interval '1 day') AT TIME ZONE tz) * 1000
      ELSE 0::float8 END
    WHEN s ~ '^\d{4}-\d\d-\d\d$' OR s !~ '^\s*\d' THEN 0::float8
    ELSE crm_ms_slow(s, tz) END
$f$;

CREATE OR REPLACE FUNCTION crm_ms(v jsonb, tz text) RETURNS float8 LANGUAGE sql STABLE PARALLEL SAFE AS $f$
  SELECT CASE WHEN jsonb_typeof(v) = 'number' THEN (v #>> '{}')::float8
              WHEN jsonb_typeof(v) = 'string' THEN CASE WHEN v = '""'::jsonb THEN 0::float8 ELSE crm_ms_text(v #>> '{}', tz) END
              WHEN v = 'true'::jsonb THEN 1::float8
              ELSE 0::float8 END
$f$;

-- the value a choice filter compares: x ?? "" (falsy_blank: x || "")
CREATE OR REPLACE FUNCTION crm_key(v jsonb, falsy_blank boolean) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $f$
  SELECT CASE
    WHEN v IS NULL OR jsonb_typeof(v) = 'null' THEN ''
    WHEN falsy_blank AND NOT crm_truthy(v) THEN ''
    WHEN jsonb_typeof(v) = 'string' THEN v #>> '{}'
    ELSE NULL END
$f$;

-- contactsOf(lead): the contacts list, or one contact made from old single-contact leads
CREATE OR REPLACE FUNCTION crm_contacts(d jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $f$
  SELECT CASE
    WHEN jsonb_typeof(d -> 'contacts') = 'array' THEN d -> 'contacts'
    WHEN crm_truthy(d -> 'contact') OR crm_truthy(d -> 'phone') OR crm_truthy(d -> 'email')
      THEN jsonb_build_array(jsonb_strip_nulls(jsonb_build_object('name', d -> 'contact', 'phone', d -> 'phone', 'email', d -> 'email')))
    ELSE '[]'::jsonb END
$f$;

-- (x || []) spread: the items of a list, a single value as itself, nothing for null
CREATE OR REPLACE FUNCTION crm_items(v jsonb) RETURNS SETOF jsonb LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $f$
  SELECT e FROM jsonb_array_elements(CASE WHEN jsonb_typeof(v) = 'array' THEN v
                                          WHEN v IS NULL OR jsonb_typeof(v) = 'null' THEN '[]'::jsonb
                                          ELSE jsonb_build_array(v) END) e
$f$;

-- [x].flat(2): a list flattened two levels; a single value as itself (null stays, as undefined does)
CREATE OR REPLACE FUNCTION crm_flat(v jsonb) RETURNS SETOF jsonb LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $f$
  SELECT CASE WHEN v IS NULL THEN 'null'::jsonb ELSE v END WHERE v IS NULL OR jsonb_typeof(v) <> 'array'
  UNION ALL
  SELECT e FROM jsonb_array_elements(CASE WHEN jsonb_typeof(v) = 'array' THEN v ELSE '[]'::jsonb END) e
    WHERE jsonb_typeof(e) <> 'array'
  UNION ALL
  SELECT e2 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(v) = 'array' THEN v ELSE '[]'::jsonb END) e,
    jsonb_array_elements(CASE WHEN jsonb_typeof(e) = 'array' THEN e ELSE '[]'::jsonb END) e2
$f$;

-- object values (Object.values(x || {}))
CREATE OR REPLACE FUNCTION crm_vals(v jsonb) RETURNS SETOF jsonb LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $f$
  SELECT e FROM jsonb_each(CASE WHEN jsonb_typeof(v) = 'object' THEN v ELSE '{}'::jsonb END) x(k, e)
$f$;

-- the text the search box looks through (matches() in index.html), lower case, fields joined by " \u0001 ".
-- hide_lead / hide_con leave out custom fields the person may not see.
CREATE OR REPLACE FUNCTION crm_hay(d jsonb, hide_lead text[], hide_con text[]) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $f$
  SELECT lower(array_to_string(ARRAY(
    SELECT CASE WHEN crm_truthy(x) THEN crm_txt(x) ELSE '' END FROM (
      SELECT d -> 'name' x, 1 o UNION ALL SELECT d -> 'source', 2 UNION ALL SELECT d -> 'desc', 3
      UNION ALL SELECT x, 4 FROM crm_items(d -> 'tags') x
      UNION ALL SELECT d -> 'url', 5 UNION ALL SELECT d -> 'address', 6
      UNION ALL SELECT y, 7 FROM (
        SELECT c, i FROM jsonb_array_elements(crm_contacts(d)) WITH ORDINALITY q(c, i)) cs,
        LATERAL (SELECT c -> 'name' y, 1 j UNION ALL SELECT c -> 'title', 2 UNION ALL SELECT c -> 'email', 3
                 UNION ALL SELECT c -> 'phone', 4 UNION ALL SELECT p, 5 FROM crm_items(c -> 'otherPhones') p
                 UNION ALL SELECT p, 6 FROM crm_items(c -> 'otherEmails') p
                 UNION ALL SELECT e, 7 FROM jsonb_each(CASE WHEN jsonb_typeof(c -> 'custom') = 'object' THEN c -> 'custom' ELSE '{}' END) w(k, e)
                   WHERE NOT (k = ANY(hide_con))) z
      UNION ALL SELECT e, 8 FROM jsonb_each(CASE WHEN jsonb_typeof(d -> 'custom') = 'object' THEN d -> 'custom' ELSE '{}' END) w(k, e)
        WHERE NOT (k = ANY(hide_lead))
    ) a), E' \u0001 '))
$f$;

CREATE OR REPLACE FUNCTION crm_hay(d jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $f$
  SELECT crm_hay(d, '{}'::text[], '{}'::text[])
$f$;
"""

INDEXES = r"""
-- each lead keeps its search text ready (Postgres updates it on every write), with a trigram index for "contains"
ALTER TABLE core_record ADD COLUMN IF NOT EXISTS hay text GENERATED ALWAYS AS (CASE WHEN collection = 'leads' THEN crm_hay(data) END) STORED;
CREATE INDEX IF NOT EXISTS crm_lead_hay_trgm ON core_record USING gin (hay gin_trgm_ops) WHERE collection = 'leads';
CREATE INDEX IF NOT EXISTS crm_act_text_trgm ON core_record USING gin (lower(data ->> 'text') gin_trgm_ops) WHERE collection = 'activities';
CREATE INDEX IF NOT EXISTS crm_task_lead ON core_record (lead_id) WHERE collection = 'tasks';
"""

DROP = r"""
DROP INDEX IF EXISTS crm_lead_hay_trgm; DROP INDEX IF EXISTS crm_act_text_trgm; DROP INDEX IF EXISTS crm_task_lead;
ALTER TABLE core_record DROP COLUMN IF EXISTS hay;
DROP FUNCTION IF EXISTS crm_hay(jsonb); DROP FUNCTION IF EXISTS crm_hay(jsonb, text[], text[]);
DROP FUNCTION IF EXISTS crm_vals(jsonb); DROP FUNCTION IF EXISTS crm_flat(jsonb); DROP FUNCTION IF EXISTS crm_items(jsonb);
DROP FUNCTION IF EXISTS crm_contacts(jsonb); DROP FUNCTION IF EXISTS crm_key(jsonb, boolean);
DROP FUNCTION IF EXISTS crm_ms(jsonb, text); DROP FUNCTION IF EXISTS crm_ms_text(text, text); DROP FUNCTION IF EXISTS crm_ms_slow(text, text);
DROP FUNCTION IF EXISTS crm_num(jsonb); DROP FUNCTION IF EXISTS crm_num_slow(jsonb);
DROP FUNCTION IF EXISTS crm_truthy(jsonb); DROP FUNCTION IF EXISTS crm_txt(jsonb); DROP FUNCTION IF EXISTS crm_txt_slow(jsonb);
"""


def forward(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return  # the server filters need Postgres; the page keeps filtering in the browser elsewhere
    with schema_editor.connection.cursor() as c:
        c.execute(FUNCS)
        c.execute(INDEXES)


def backward(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as c:
        c.execute(DROP)


class Migration(migrations.Migration):
    dependencies = [("core", "0007_gone")]
    operations = [migrations.RunPython(forward, backward)]
