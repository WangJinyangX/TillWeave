package io.tillweave.reports;

import io.tillweave.reports.AgentClient.Check;
import io.tillweave.reports.AgentClient.Failure;
import io.tillweave.reports.InquiryAnswers.Question;
import io.tillweave.reports.InquiryAnswers.Trace;
import io.tillweave.reports.InquiryAnswers.Use;
import io.tillweave.reports.InquiryEvidence.Fact;
import io.tillweave.reports.InquiryEvidence.Tool;
import java.util.*;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;

class InquiryPolicyTest {
    @Test
    void refundDominanceRequiresTradingEvidenceBeforeProductBreakdown() {
        var data = Map.of("compare.0.paid", "-100", "compare.0.refund", "600");
        assertEquals(List.of(new Use(Tool.transactions,0)),
            InquiryPolicy.required(Question.explain,1,data));
        var focused = new HashMap<>(data);
        focused.put("coverage.0.focus","selected product");
        assertEquals(List.of(new Use(Tool.transactions,0), new Use(Tool.breakdown,0)),
            InquiryPolicy.required(Question.explain,1,focused));
    }

    @Test
    void aggregateCoveragePreservesFullSelectionWithoutSampling() {
        assertEquals(List.of(new Use(Tool.coverage,0)),
            InquiryPolicy.required(Question.coverage,10,Map.of()));
        for (int count : List.of(6,10,50)) {
            assertEquals(List.of(new Use(Tool.store_products,0)),InquiryPolicy.required(Question.explain,count,Map.of()));
        }
        var five=InquiryPolicy.required(Question.explain,5,Map.of());
        assertEquals(6,five.size());
        assertEquals(new Use(Tool.store_products,0),five.getFirst());
        for (int i=1;i<=5;i++) assertEquals(new Use(Tool.breakdown,i),five.get(i));
        assertEquals(List.of(new Use(Tool.store_products,0), new Use(Tool.breakdown,1),
            new Use(Tool.breakdown,2)), InquiryPolicy.required(Question.explain,2,Map.of()));
        assertEquals("single_store_required", assertThrows(Failure.class,
            () -> InquiryPolicy.required(Question.refund,2,Map.of())).reason);
    }

    @Test
    void beforeAndDuringShortageBothNeedCitations() {
        var facts = new LinkedHashMap<String,Fact>();
        facts.put("transactions.0.segment_1",new Fact("segment_1","before","-8",null,null,
            new Investigation.Segment(0,1800,"有货","12","20","-8")));
        facts.put("transactions.0.segment_2",new Fact("segment_2","during","-14",null,null,
            new Investigation.Segment(1800,3600,"缺货","0","14","-14")));
        assertEquals(List.of("transactions.0.segment_1","transactions.0.segment_2"),
            InquiryPolicy.essential(Question.shortage,List.of(new Use(Tool.transactions,0)),facts));
    }

    @Test
    void bothRefundDatesAndNoRefundsAreDifferentEvidence() {
        var facts = new LinkedHashMap<String,Fact>();
        facts.put("transactions.0.no_refunds",new Fact("no_refunds","current","0"));
        facts.put("transactions.0.prior_refund_day_1",new Fact("prior_refund_day_1","baseline","100"));
        assertEquals(List.of("transactions.0.no_refunds","transactions.0.prior_refund_day_1"),
            InquiryPolicy.essential(Question.refund,List.of(),facts));
        assertEquals(Check.refund_records, InquiryPolicy.nextCheck(trace(Question.refund,Check.stock_log),facts));
        facts.remove("transactions.0.prior_refund_day_1");
        facts.put("transactions.0.prior_no_refunds",new Fact("prior_no_refunds","baseline","0"));
        assertEquals(Check.none, InquiryPolicy.nextCheck(trace(Question.refund,Check.stock_log),facts));
    }

    @Test
    void outputRecommendationUsesFactsWithoutChangingRecordedModelChoice() {
        var trace = trace(Question.explain,Check.stock_log);
        var facts = Map.of("compare.0.paid", new Fact("paid","payment","0"),
            "compare.0.refund", new Fact("refund","refund","100"),
            "transactions.0.refund_day_1", new Fact("refund_day_1","refund","100"));
        assertEquals(Check.refund_records, InquiryPolicy.nextCheck(trace,facts));
        assertEquals(Check.stock_log, trace.check());
    }

    private static Trace trace(Question question,Check check) {
        return new Trace("complete",question,"fixture",1,0,0,0,0,List.of(),check,List.of(),List.of());
    }
}