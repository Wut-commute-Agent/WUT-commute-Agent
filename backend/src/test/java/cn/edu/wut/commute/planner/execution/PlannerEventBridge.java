package cn.edu.wut.commute.planner.execution;

import java.util.List;
import java.util.concurrent.TimeUnit;
import org.springframework.context.ConfigurableApplicationContext;
import static org.junit.jupiter.api.Assertions.*;

/** Test-only access to the planner's bounded execution event stream. */
public final class PlannerEventBridge {
    public record Event(long sequence, long leaseId, String action, int occupied, int waiting, int executing, String outcome) {}
    private final PlannerCli<?> planner;
    public PlannerEventBridge(ConfigurableApplicationContext context) { planner = context.getBean(PlannerCli.class); }
    public List<Event> after(long sequence) {
        return planner.eventsAfter(sequence).stream().map(e -> new Event(e.sequence(), e.leaseId(), e.action(),
                e.occupied(), e.waiting(), e.executing(), e.outcome())).toList();
    }
    public long cursor() { var events = after(0); return events.isEmpty() ? 0 : events.get(events.size() - 1).sequence(); }
    public List<Event> await(long cursor, String action, int count, long seconds) throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds);
        List<Event> events;
        do {
            events = after(cursor).stream().filter(e -> e.action().equals(action)).toList();
            if (events.size() >= count) return events;
            Thread.sleep(2);
        } while (System.nanoTime() < deadline);
        fail("Expected " + count + " " + action + " events; got " + events);
        return List.of();
    }
}
