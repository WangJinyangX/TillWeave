package io.tillweave.reports;

import io.tillweave.reports.InquiryEvidence.Fact;
import java.math.BigInteger;
import java.util.*;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;
import static org.junit.jupiter.api.Assertions.*;

class StoreContributionsTest {
    private final JsonMapper json = JsonMapper.builder().build();

    private static Overview.Amounts amount(String paid, String refund, String net) {
        return new Overview.Amounts(paid,refund,net,0,null);
    }
    private static Map<String,Fact> byKey(List<Fact> facts) {
        var result=new HashMap<String,Fact>();
        for (var fact:facts) assertNull(result.put(fact.key(),fact));
        return result;
    }

    @Test void rankingUsesSignedExactChangesAndDisclosesTheRemainderWithoutAllocatingRefunds() {
        // Independent cash ledger: all new payment 7.19, old 5.55. Refund only in current period (2.00).
        // Tied +3.00/-3.00 in distinct SKUs; +1.00 other, +0.64 paid but not allocated.
        var current=json.readTree("""
            {"C":{"paid_fen":100},"B":{"paid_fen":0},"A":{"paid_fen":400}}
            """);
        var prior=json.readTree("""
            {"A":{"paid_fen":100},"B":{"paid_fen":300}}
            """);
        var list=new ArrayList<Fact>();
        var pair=new StoreContributions.Slices(6,current,prior,BigInteger.valueOf(64),json.readTree("{\"A\":\"Same label\",\"B\":\"Same label\"}"));
        assertTrue(pair.add(list,amount("7.19","2.00","5.19"),amount("5.55","0.00","5.55")));
        var f=byKey(list);
        assertEquals("1.64",f.get("s6_paid").value());
        assertEquals("2.00",f.get("s6_refund").value());
        assertEquals("-0.36",f.get("s6_net").value());
        assertEquals("A",f.get("s6_item_1").sku());
        assertEquals("3.00",f.get("s6_item_1").value());
        assertEquals("B",f.get("s6_item_2").sku());
        assertTrue(f.get("s6_item_1").label().startsWith("Same label · A"));
        assertTrue(f.get("s6_item_2").label().startsWith("Same label · B"));
        assertEquals("-3.00",f.get("s6_item_2").value());
        assertEquals("1.00",f.get("s6_other").value());
        assertEquals("0.64",f.get("s6_pending").value());
    }

    @Test void absentLinesDoNotBecomeZeroOrAFabricatedProduct() {
        var list=new ArrayList<Fact>();
        var pair = new StoreContributions.Slices(2,json.readTree("{}"),json.readTree("null"),BigInteger.TEN,json.readTree("{}"));
        assertFalse(pair.add(list,amount("4.10","0.00","4.10"),amount("4.00","0.00","4.00")));
        var f=byKey(list);
        assertEquals(Set.of("s2_paid","s2_refund","s2_net","s2_gap"),f.keySet());
        assertTrue(f.get("s2_gap").value().startsWith("上周"));
    }

    @Test void emptyPublishedWindowIsDifferentFromMissingEvidence() {
        var list=new ArrayList<Fact>();
        var pair=new StoreContributions.Slices(10,json.readTree("{}"),json.readTree("{}"),BigInteger.ZERO,json.readTree("{}"));
        assertTrue(pair.add(list,amount("0.00","0.00","0.00"),amount("0.00","0.00","0.00")));
        var f=byKey(list);
        assertFalse(f.containsKey("s10_gap"));
        assertEquals("0.00",f.get("s10_other").value());
        assertEquals("0.00",f.get("s10_pending").value());
    }
}
