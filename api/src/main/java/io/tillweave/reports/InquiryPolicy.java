package io.tillweave.reports;

import io.tillweave.reports.AgentClient.Check;
import io.tillweave.reports.AgentClient.Failure;
import io.tillweave.reports.InquiryAnswers.Question;
import io.tillweave.reports.InquiryAnswers.Trace;
import io.tillweave.reports.InquiryAnswers.Use;
import io.tillweave.reports.InquiryEvidence.Fact;
import io.tillweave.reports.InquiryEvidence.Tool;
import java.math.BigDecimal;
import java.util.*;

final class InquiryPolicy {
    private InquiryPolicy() {}

    static List<Use> required(Question question, int stores, Map<String,String> initial) {
        if (question==Question.coverage) return List.of(new Use(Tool.coverage,0));
        var breakdown = new Use(Tool.breakdown,0);
        var transactions = new Use(Tool.transactions,0);
        if (stores>1) {
            if (question!=Question.explain && question!=Question.injection) throw new Failure("single_store_required");
            // A single batch covers every selected store when per-store drill-down cannot fit.
            if (stores>5) return List.of(new Use(Tool.store_products,0));
            var steps = new ArrayList<Use>();
            steps.add(new Use(Tool.store_products,0));
            for (int i=1;i<=stores;i++) steps.add(new Use(Tool.breakdown,i));
            return steps;
        }
        if (question==Question.recovery) return List.of(new Use(Tool.review,0));
        if (question==Question.refund) return List.of(transactions);
        var paid = new BigDecimal(initial.get("compare.0.paid"));
        var refund = new BigDecimal(initial.get("compare.0.refund"));
        boolean focused = initial.containsKey("coverage.0.focus");
        if (refund.abs().compareTo(paid.abs())>0) {
            return focused ? List.of(transactions,breakdown) : List.of(transactions);
        }
        if (focused || question==Question.shortage || question==Question.before || paid.signum()<0) {
            return List.of(breakdown,transactions);
        }
        return List.of(paid.signum()==0 ? new Use(Tool.coverage,0) : breakdown);
    }

    // Keep the original model choice in the trace. Apply the same evidence rules on reread.
    static Check nextCheck(Trace trace, Map<String,Fact> facts) {
        if (!trace.status().equals("complete")) return null;
        if (trace.question()==Question.refund) {
            return facts.containsKey("transactions.0.no_refunds") && facts.containsKey("transactions.0.prior_no_refunds")
                ? Check.none : Check.refund_records;
        }
        if (trace.question()!=Question.recovery && trace.question()!=Question.coverage &&
            !facts.containsKey("coverage.0.focus") && facts.containsKey("transactions.0.refund_day_1") &&
            new BigDecimal(facts.get("compare.0.paid").value()).signum()==0 &&
            new BigDecimal(facts.get("compare.0.refund").value()).signum()>0) {
            return Check.refund_records;
        }
        return trace.check();
    }

    static List<String> essential(Question question, List<Use> tools, Map<String,Fact> facts) {
        var keys = new ArrayList<String>();
        if (question==Question.recovery) {
            if (facts.containsKey("review.0.no_measure")) keys.add("review.0.no_measure");
            else keys.addAll(List.of("review.0.effective","review.0.day","review.0.week"));
            return keys;
        }
        if (facts.containsKey("store_products.0.covered")) keys.add("store_products.0.covered");
        if (facts.containsKey("breakdown.0.selected")) keys.add("breakdown.0.selected");
        for (var use : tools) {
            if (use.tool()==Tool.breakdown && use.position()>0) {
                var prefix = "breakdown."+use.position()+".";
                keys.add(prefix+(facts.containsKey(prefix+"item_1") ? "item_1" : "no_items"));
                if (facts.containsKey(prefix+"item_2")) keys.add(prefix+"item_2");
            }
        }
        if (question==Question.refund || facts.containsKey("transactions.0.refund_day_1")) {
            keys.add(facts.containsKey("transactions.0.no_refunds") ?
                "transactions.0.no_refunds" : "transactions.0.refund_day_1");
        }
        if (question==Question.refund) {
            keys.add(facts.containsKey("transactions.0.prior_no_refunds") ?
                "transactions.0.prior_no_refunds" : "transactions.0.prior_refund_day_1");
        } else if (facts.containsKey("transactions.0.stock_gap")) {
            keys.add("transactions.0.stock_gap");
            if (facts.containsKey("breakdown.0.selected") && facts.containsKey("transactions.0.segment_1")) {
                keys.add("transactions.0.segment_1");
            }
        } else if (facts.containsKey("transactions.0.segment_1")) {
            String before = null;
            for (var entry : facts.entrySet()) {
                var segment = entry.getValue().segment();
                if (segment==null) continue;
                if (segment.state().equals("缺货")) {
                    if (before!=null) keys.add(before);
                    keys.add(entry.getKey());
                    return keys;
                }
                if (before==null && segment.state().equals("有货") && new BigDecimal(segment.change()).signum()<0) {
                    before = entry.getKey();
                }
            }
            keys.add("transactions.0.segment_1");
        }
        return keys;
    }

}
