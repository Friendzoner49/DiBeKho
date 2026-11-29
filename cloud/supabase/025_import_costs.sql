-- DiBeKho cloud, step 025 (app migration 014; the owner, 29/11/2026): import prices of goods-in receipts, which only
-- the owner may see and type. Run AFTER 024 (run 008 or 016 again -> run this again). Safe to run again.
--
-- 1. receipt_costs: one row per goods-in line (currency, unit cost). Read by role 'desktop' only.
-- 2. sync_pull gives its rows to the owner only, but max_rev counts them for everyone: a staff machine whose cursor
--    stayed below core_max_rev() would have every request closed as stale. 'costs' says whether they were included.
-- 3. push_request_send drops them from a staff batch.
-- 4. web_receipt_costs: the web's 'Sửa giá nhập' button. Prices only, never the goods or the stock.
-- 5. A line deleted takes its price along, also when the writer knows nothing of prices (an older app restoring or
--    deleting all): a price left without its line would stop every machine that pulls it. Checked when the write ends,
--    so a restore that deletes a line and writes it again keeps the price.

create or replace function public.web_api_version() returns integer language sql immutable as $$
    select 25
$$;

create table if not exists public.receipt_costs (
    id uuid primary key,
    line_id uuid not null references public.document_lines(id) deferrable initially deferred,
    currency text not null default 'VND' check (currency in ('VND', 'CNY', 'USD')),
    unit_cost double precision,
    rev bigint not null default 0,
    deleted boolean not null default false,
    updated_at timestamptz not null default now(),
    origin text not null default ''
);
create index if not exists receipt_costs_rev on public.receipt_costs (rev);
create index if not exists receipt_costs_line on public.receipt_costs (line_id);
drop trigger if exists receipt_costs_touch on public.receipt_costs;
create trigger receipt_costs_touch before insert or update on public.receipt_costs
    for each row execute function public.core_touch();
alter table public.receipt_costs enable row level security;
drop policy if exists receipt_costs_read on public.receipt_costs;
create policy receipt_costs_read on public.receipt_costs for select using (public.my_role() = 'desktop');

create or replace function public.receipt_costs_follow_line() returns trigger
language plpgsql security definer set search_path = public as $$
begin
    if exists (select 1 from document_lines where id = new.id and deleted) then
        update receipt_costs set deleted = true, origin = new.origin where line_id = new.id and not deleted;
    end if;
    return null;
end $$;
drop trigger if exists receipt_costs_follow on public.document_lines;
create constraint trigger receipt_costs_follow after update on public.document_lines
    deferrable initially deferred for each row when (new.deleted) execute function public.receipt_costs_follow_line();

create or replace function public.core_tables() returns text[] language sql immutable as $$
    select array['suppliers', 'customers', 'products', 'product_aliases', 'ignored_lines', 'documents',
                 'document_lines', 'receipt_costs', 'stock_movements', 'document_skipped_lines', 'meta']
$$;

create or replace function public.sync_pull(p_after bigint) returns jsonb
language plpgsql security definer set search_path = public as $$
declare t text; rows jsonb; out jsonb := '{}'; top bigint := p_after; x bigint;
    owner boolean := coalesce(public.my_role() = 'desktop', false);
begin
    if public.my_role() is null then raise exception 'not allowed'; end if;
    perform pg_advisory_xact_lock_shared(4242);
    foreach t in array core_tables() loop
        execute format('select coalesce(jsonb_agg(to_jsonb(x) - ''updated_at'' - ''origin'' order by rev), ''[]''), '
                       'coalesce(max(rev), 0) from public.%I x where rev > $1', t) into rows, x using p_after;
        if t = 'receipt_costs' and not owner then rows := '[]'; end if;
        out := out || jsonb_build_object(t, rows);
        top := greatest(top, x);
    end loop;
    return jsonb_build_object('tables', out, 'max_rev', top, 'costs', owner);
end $$;

revoke all on function public.sync_pull(bigint) from public, anon;
grant execute on function public.sync_pull(bigint) to authenticated;

-- as in 016, without the import prices
create or replace function public.push_request_send(p_device text, p_base bigint, p_batch jsonb, p_summary jsonb)
returns jsonb language plpgsql security definer set search_path = public as $$
declare v_id uuid; v_name text;
begin
    if public.my_role() is distinct from 'editor' then raise exception 'not allowed'; end if;
    if jsonb_typeof(p_batch) is distinct from 'object' or jsonb_typeof(p_summary) is distinct from 'array' then
        raise exception 'bad request';
    end if;
    p_batch := p_batch - 'receipt_costs';
    select coalesce(nullif(p.display_name, ''), split_part(u.email, '@', 1), '') into v_name
    from auth.users u left join public.profiles p on p.user_id = u.id where u.id = auth.uid();
    delete from public.push_requests where status <> 'pending' and decided_at < now() - interval '30 days';
    update public.push_requests set batch = p_batch, summary = p_summary, base_rev = p_base, created_at = now(),
                                    sender = coalesce(v_name, '')
    where created_by = auth.uid() and device = p_device and status = 'pending' returning id into v_id;
    if v_id is null then
        insert into public.push_requests(created_by, sender, device, base_rev, batch, summary)
        values (auth.uid(), coalesce(v_name, ''), p_device, p_base, p_batch, p_summary) returning id into v_id;
    end if;
    return jsonb_build_object('id', v_id);
end $$;

revoke all on function public.push_request_send(text, bigint, jsonb, jsonb) from public, anon;
grant execute on function public.push_request_send(text, bigint, jsonb, jsonb) to authenticated;

-- p: {document_id, currency: 'VND' | 'CNY' | 'USD', lines: [{line_id, unit_cost: number or null = blank}]}
create or replace function public.web_receipt_costs(p jsonb) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
    doc public.documents; cur text := p ->> 'currency'; ln record; e jsonb; cost double precision; keep uuid;
begin
    if public.my_role() is distinct from 'desktop' then raise exception 'not allowed'; end if;
    if cur is null or cur not in ('VND', 'CNY', 'USD') then raise exception 'Loại tiền không đúng.'; end if;
    perform pg_advisory_xact_lock(4242);
    select * into doc from documents where id = (p ->> 'document_id')::uuid and not deleted;
    if not found or doc.kind <> 'receipt' or doc.status <> 'active' or doc.receipt_source = 'return' then
        raise exception 'Phiếu này đã được sửa hoặc huỷ. Hãy tải lại trang.';
    end if;
    for ln in select id from document_lines where document_id = doc.id and not deleted loop
        e := null;
        select x into e from jsonb_array_elements(coalesce(p -> 'lines', '[]')) x
        where x ->> 'line_id' = ln.id::text limit 1;
        cost := nullif(e ->> 'unit_cost', '')::double precision;
        if cost < 0 or cost = 'NaN' or cost = 'Infinity' then raise exception 'Đơn giá không được âm.'; end if;
        select id into keep from receipt_costs where line_id = ln.id and not deleted order by rev desc limit 1;
        if keep is null then
            insert into receipt_costs(id, line_id, currency, unit_cost, origin)
            values (gen_random_uuid(), ln.id, cur, cost, 'web');
        else
            update receipt_costs set currency = cur, unit_cost = cost, origin = 'web' where id = keep;
            update receipt_costs set deleted = true, origin = 'web' where line_id = ln.id and id <> keep and not deleted;
        end if;
    end loop;
    return jsonb_build_object('ok', true);
end $$;

revoke all on function public.web_receipt_costs(jsonb) from public, anon;
grant execute on function public.web_receipt_costs(jsonb) to authenticated;
