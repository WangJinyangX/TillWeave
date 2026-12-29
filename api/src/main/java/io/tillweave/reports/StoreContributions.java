package io.tillweave.reports;

import io.tillweave.reports.InquiryEvidence.Fact;
import io.tillweave.reports.InquiryFrames.Location;
import java.math.BigInteger;
import java.util.*;
import java.util.stream.Collectors;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Component;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Reads only the immutable published version pairs in an authorized inquiry; no model-side arithmetic. */
@Component
final class StoreContributions {
    private final JdbcClient db;
    private final JsonMapper json;

    StoreContributions(JdbcClient db, JsonMapper json) {
        this.db = db;
        this.json = json;
    }

    private static String ids(List<UUID> values) {
        return values.stream().map(UUID::toString).collect(Collectors.joining(",", "{", "}"));
    }

    List<Fact> read(List<Location> scope, String account) {
        var facts = new ArrayList<Fact>();
        var pairs = db.sql("""
            select q.pos, coalesce(a.result->'products','null'::jsonb) a_products,
                   coalesce(b.result->'products','null'::jsonb) b_products,
                   coalesce((select jsonb_object_agg(names.sku,names.label) from
                     (select event.sku,string_agg(distinct event.name,' / ' order by event.name) label
                      from tw.version_event event where event.version_id in (q.current_id,q.baseline_id)
                        and event.kind='line' and event.sku is not null and event.name is not null group by event.sku) names),'{}'::jsonb) labels,
                   (select coalesce(sum((p->>'window_fen')::numeric),0) from jsonb_array_elements(a.result->'pending') p)
                   - (select coalesce(sum((p->>'window_fen')::numeric),0) from jsonb_array_elements(b.result->'pending') p) pending
            from unnest(cast(:stores as uuid[]),cast(:current as uuid[]),cast(:baseline as uuid[]))
                 with ordinality q(store_id,current_id,baseline_id,pos)
            join tw.store s on s.store_id=q.store_id and s.active
            join tw.region r using(tenant_id,region_id)
            join tw.metric_version a on a.store_id=q.store_id and a.version_id=q.current_id and a.tenant_id=s.tenant_id
            join tw.metric_version b on b.store_id=q.store_id and b.version_id=q.baseline_id and b.tenant_id=s.tenant_id
            join tw.input_clock c on c.tenant_id=s.tenant_id and c.store_id=q.store_id
            where r.active and a.generation=c.generation and b.generation=c.generation and (
                exists(select from tw.region_grant g where g.account_id=tw.active_account(:account) and g.region_id=s.region_id)
                or exists(select from tw.store_grant g where g.account_id=tw.active_account(:account) and g.store_id=s.store_id))
            order by q.pos
            """).param("stores",ids(scope.stream().map(Location::store).toList()))
            .param("current",ids(scope.stream().map(r->r.current().version()).toList()))
            .param("baseline",ids(scope.stream().map(r->r.baseline().version()).toList()))
            .param("account",account).query((rs,i)->new Slices(rs.getInt("pos"),
                json.readTree(rs.getString("a_products")),json.readTree(rs.getString("b_products")),
                rs.getBigDecimal("pending").toBigIntegerExact(),json.readTree(rs.getString("labels")))).list();
        if (pairs.size()!=scope.size()) throw new ResponseStatusException(HttpStatus.CONFLICT);
        int covered=0;
        for (var pair:pairs) {
            var store=scope.get(pair.pos()-1);
            if (pair.add(facts,store.current().amounts(),store.baseline().amounts())) covered++;
        }
        facts.addFirst(new Fact("covered","两期商品明细齐全的门店",covered+"/"+scope.size()));
        return facts;
    }

    record Slices(int pos, JsonNode current, JsonNode baseline, BigInteger pending, JsonNode labels) {
        private static BigInteger fen(String yuan) {
            return new java.math.BigDecimal(yuan).movePointRight(2).toBigIntegerExact();
        }

        boolean add(List<Fact> facts, Overview.Amounts now, Overview.Amounts then) {
            var prefix="s"+pos+"_";
            var paid=fen(now.paid()).subtract(fen(then.paid()));
            var refund=fen(now.refund()).subtract(fen(then.refund()));
            var net=fen(now.net()).subtract(fen(then.net()));
            facts.add(new Fact(prefix+"paid","全店实付变化（元）",Overview.yuan(paid)));
            facts.add(new Fact(prefix+"refund","全店成功退款增加额（元）",Overview.yuan(refund)));
            facts.add(new Fact(prefix+"net","全店净销售变化（元）",Overview.yuan(net)));
            if (current.isNull() || baseline.isNull()) {
                String period=current.isNull() ? (baseline.isNull() ? "两期" : "本期") : "上周";
                facts.add(new Fact(prefix+"gap","商品证据缺口",period+"商品行分片不齐，不能归因"));
                return false;
            }
            var changes=new TreeMap<String,BigInteger>();
            current.properties().forEach(e->changes.put(e.getKey(),e.getValue().get("paid_fen").bigIntegerValue()));
            baseline.properties().forEach(e->changes.merge(e.getKey(),e.getValue().get("paid_fen").bigIntegerValue().negate(),BigInteger::add));
            var order=changes.entrySet().stream()
                .sorted(Comparator.<Map.Entry<String,BigInteger>,BigInteger>comparing(e->e.getValue().abs()).reversed()
                    .thenComparing(Map.Entry::getKey)).toList();
            BigInteger remaining=BigInteger.ZERO;
            for (int i=0;i<order.size();i++) {
                var item=order.get(i);
                if (i<2) {
                    // Names are from the two bound publications, not today's catalogue; identity is always the SKU.
                    var name = labels.path(item.getKey());
                    var label = name.isString() ? name.stringValue()+" · "+item.getKey() : item.getKey();
                    facts.add(new Fact(prefix+"item_"+(i+1),label+" 实付变化（元）",
                        Overview.yuan(item.getValue()),null,item.getKey(),null));
                } else remaining=remaining.add(item.getValue());
            }
            facts.add(new Fact(prefix+"other","其他 "+Math.max(0,order.size()-2)+" 种商品实付合计变化（元）",Overview.yuan(remaining)));
            facts.add(new Fact(prefix+"pending","未分配成交额变化（元）",Overview.yuan(pending)));
            return true;
        }
    }
}
