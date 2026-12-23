-- Online orders: the company that bought, apart from the marketplace (app migration 016). documents.platform names
-- the marketplace when the customer is that company; '' = the customer is the marketplace. web_issue takes
-- {platform}; web_issue_edit goes through web_issue. Safe to run again.

alter table public.documents add column if not exists platform text not null default '';

-- the web checks this before it saves an online order with a company (an older cloud would drop the marketplace)
create or replace function public.web_api_version() returns integer language sql immutable as $$
    select 27
$$;

create or replace function public.web_issue(p jsonb) returns jsonb
language plpgsql security definer set search_path = public as $$
declare
    v_at timestamp; v_day date; v_code text; doc uuid := gen_random_uuid(); cust uuid;
    v_name text := dbk_clean(p ->> 'customer'); v_phone text := dbk_clean(p ->> 'phone');
    v_norm text; e jsonb; i integer := 0; pid uuid; qm double precision; qo double precision; qb double precision; qs double precision; q double precision;
    price double precision; amt double precision; total double precision := 0; priced boolean := false;
    pr public.products; places integer[] := '{}'; line_place integer; made jsonb := '{}'::jsonb; k text;
    line_ids jsonb := '[]'::jsonb;
    v_online boolean := coalesce(p ->> 'online', '') = 'true';
    v_platform text := dbk_clean(p ->> 'platform');  -- only beside a named company
begin
    perform dbk_owner();
    v_at := dbk_now();
    v_day := dbk_date(p -> 'doc_date');
    if v_name = '' then raise exception 'Hãy chọn hoặc ghi tên khách.'; end if;
    if p -> 'lines' is null or jsonb_typeof(p -> 'lines') <> 'array' or jsonb_array_length(p -> 'lines') = 0 then
        raise exception 'Phiếu chưa có dòng hàng nào.';
    end if;
    if v_online and v_platform = '' and dbk_clean(coalesce(p ->> 'contact', '') || v_phone || coalesce(p ->> 'address', '') ||
                                                  coalesce(p ->> 'email', '')) <> '' then
        raise exception 'Có thông tin liên hệ nhưng chưa ghi tên công ty.';
    end if;
    v_norm := dbk_phone(v_phone);
    if v_norm <> '' then
        select id into cust from customers where not deleted and phone_norm = v_norm order by created_at limit 1;
    end if;
    if cust is null then
        select id into cust from customers where not deleted and dbk_unaccent(name) = dbk_unaccent(v_name)
        order by created_at limit 1;
    end if;
    if cust is null then
        cust := gen_random_uuid();
        insert into customers(id, name, contact, phone, phone_norm, address, tax_code, email, created_at, origin)
        values (cust, v_name, dbk_clean(p ->> 'contact'), v_phone, v_norm, dbk_clean(p ->> 'address'),
                dbk_clean(p ->> 'tax_code'), dbk_clean(p ->> 'email'), v_at, 'web');
    else
        update customers set contact = case when contact = '' then dbk_clean(p ->> 'contact') else contact end,
                             phone = case when phone = '' then v_phone else phone end,
                             phone_norm = case when phone_norm = '' then v_norm else phone_norm end,
                             address = case when address = '' then dbk_clean(p ->> 'address') else address end,
                             tax_code = case when tax_code = '' then dbk_clean(p ->> 'tax_code') else tax_code end,
                             email = case when email = '' then dbk_clean(p ->> 'email') else email end,
                             origin = 'web'
        where id = cust;
    end if;
    v_code := case when v_online then dbk_next_online_code() else dbk_next_issue_code('W') end;
    insert into documents(id, kind, code, code_norm, doc_date, customer_id, created_at, location_id, location_set,
                          prices_read, source_file, ref_code, platform, origin)
    values (doc, 'delivery', v_code, v_code, v_day, cust, v_at, 1, true, true, 'PhieuXuat_' || v_code || '.xlsx',
            case when v_online then dbk_clean(p ->> 'ref_code') else '' end,
            case when v_online then v_platform else '' end, 'web');
    for e in select * from jsonb_array_elements(p -> 'lines') loop
        begin
            qm := coalesce(nullif(e ->> 'qty_main', '')::double precision, 0);
            qo := coalesce(nullif(e ->> 'qty_office', '')::double precision, 0);
            qb := coalesce(nullif(e ->> 'qty_bn', '')::double precision, 0);
            qs := coalesce(nullif(e ->> 'qty_online', '')::double precision, 0);
            price := nullif(e ->> 'unit_price', '')::double precision;
        exception when others then
            raise exception 'Dòng hàng không hợp lệ.';
        end;
        if qm < 0 or qo < 0 or qb < 0 or qs < 0 or coalesce(price, 0) < 0 or qm = 'NaN' or qo = 'NaN' or qb = 'NaN'
           or qs = 'NaN' or price = 'NaN' then
            raise exception 'Số lượng và đơn giá không được âm.';
        end if;
        if (v_online and qm + qo + qb > 0) or (not v_online and qs > 0) then
            raise exception 'Đơn online chỉ lấy hàng ở Kho sàn TMĐT; đơn thường không lấy ở Kho sàn TMĐT.';
        end if;
        q := qm + qo + qb + qs;
        if q <= 0 then
            line_ids := line_ids || 'null'::jsonb;
            continue;
        end if;
        if jsonb_typeof(e -> 'new') = 'object' then
            if dbk_clean(e -> 'new' ->> 'name_vi') = '' then raise exception 'Mặt hàng mới phải có tên.'; end if;
            k := replace(dbk_unaccent(dbk_clean(e -> 'new' ->> 'name_vi')), ' ', '') || '|' ||
                 replace(dbk_unaccent(dbk_clean(e -> 'new' ->> 'spec')), ' ', '') || '|' ||
                 replace(dbk_unaccent(dbk_clean(e -> 'new' ->> 'variant')), ' ', '');
            if not made ? k then
                made := made || jsonb_build_object(k, web_product_add((e -> 'new') || '{"allow_duplicate": true}'::jsonb) ->> 'id');
            end if;
            pid := (made ->> k)::uuid;
        else
            begin
                pid := (e ->> 'product_id')::uuid;
            exception when others then
                raise exception 'Dòng hàng không hợp lệ.';
            end;
        end if;
        select * into pr from products where id = pid and not deleted;
        if not found then
            raise exception 'Mặt hàng không còn trong danh mục (đã bị gộp hoặc xoá). Hãy tải lại trang.';
        end if;
        line_ids := line_ids || to_jsonb(pid::text);
        i := i + 1;
        amt := case when price is null then null else round((q * price)::numeric, 2)::double precision end;
        if amt is not null then total := total + amt; priced := true; end if;
        -- one place: the line's own; several: none (the movements say how many came from where)
        line_place := case when (qm > 0)::int + (qo > 0)::int + (qb > 0)::int > 1 then null
                           when qs > 0 then 4 when qb > 0 then 3 when qo > 0 then 2 else 1 end;
        insert into document_lines(id, document_id, line_no, product_id, qty, raw_name, raw_spec, note, unit_price,
                                   amount, location_id, origin)
        values (gen_random_uuid(), doc, 9 + i, pid, q,
                case when pr.name_zh <> '' and trim(pr.name_vi || ' ' || coalesce(pr.variant, '')) <> ''
                     then pr.name_zh || E'\n' || trim(pr.name_vi || ' ' || coalesce(pr.variant, ''))
                     else coalesce(nullif(trim(pr.name_vi || ' ' || coalesce(pr.variant, '')), ''), pr.name_zh) end,
                pr.spec, dbk_clean(e ->> 'note'), price, amt, line_place, 'web');
        if qm > 0 then
            perform dbk_move(pid, -qm, doc, 'delivery_out', v_day, 1, v_at);
            places := array_append(places, 1);
        end if;
        if qo > 0 then
            perform dbk_move(pid, -qo, doc, 'delivery_out', v_day, 2, v_at);
            places := array_append(places, 2);
        end if;
        if qb > 0 then
            perform dbk_move(pid, -qb, doc, 'delivery_out', v_day, 3, v_at);
            places := array_append(places, 3);
        end if;
        if qs > 0 then
            perform dbk_move(pid, -qs, doc, 'delivery_out', v_day, 4, v_at);
            places := array_append(places, 4);
        end if;
    end loop;
    if i = 0 then raise exception 'Phiếu chưa có dòng hàng nào.'; end if;
    update documents set location_id = case when places[1] = all(places) then places[1] else 1 end,
                         fee_amount = case when priced then 0 end,
                         note_total = case when priced then total end
    where id = doc;
    -- product_ids: the product of each line sent, in order (null = no quantity), so the page writes the new products'
    -- codes into the file it makes next
    return jsonb_build_object('id', doc, 'code', v_code, 'product_ids', line_ids);
end $$;

notify pgrst, 'reload schema';
