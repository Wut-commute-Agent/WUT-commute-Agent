package cn.edu.wut.commute.planner.execution;

import java.io.BufferedWriter;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.OutputStreamWriter;
import java.nio.ByteBuffer;
import java.nio.channels.Channels;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.PosixFilePermissions;
import java.util.ArrayDeque;
import java.util.EnumSet;
import java.util.List;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/** Bounded local observation and opt-in close artifact. Never performs I/O in record(). */
final class PlannerExecutionEvidence {
    static final int MAX_EVENTS = 32768;
    static final String HEADER = "sequence,nanoTime,leaseId,action,occupied,waiting,executing,outcome\n";
    private final ArrayDeque<PlannerCli.ExecutionEvent> recent = new ArrayDeque<>();
    private final ArrayDeque<PlannerCli.ExecutionEvent> captured;
    private final ArtifactWriter writer;
    private boolean overflow, sealed;
    private volatile boolean complete;

    @FunctionalInterface interface ArtifactWriter {
        void write(List<PlannerCli.ExecutionEvent> events, long deadline) throws Exception;
    }

    PlannerExecutionEvidence() { this(Boolean.getBoolean("wut.planner.executionEvidence"), PlannerExecutionEvidence::writeArtifact); }
    PlannerExecutionEvidence(boolean enabled, ArtifactWriter writer) {
        captured = enabled ? new ArrayDeque<>() : null;
        this.writer = writer;
    }

    synchronized void record(PlannerCli.ExecutionEvent event) {
        if (recent.size() == 256) recent.removeFirst();
        recent.addLast(event);
        if (captured == null || sealed) return;
        if (captured.size() == MAX_EVENTS) overflow = true;
        else captured.addLast(event);
    }

    synchronized List<PlannerCli.ExecutionEvent> after(long sequence) {
        return recent.stream().filter(event -> event.sequence() > sequence).toList();
    }

    void requireComplete() {
        if (captured != null && !complete) throw failure();
    }

    void finish(long deadline, boolean confirmed) {
        if (captured == null) return;
        List<PlannerCli.ExecutionEvent> snapshot;
        synchronized (this) {
            if (complete) return;
            if (sealed || overflow || !confirmed || deadline - System.nanoTime() <= 0) throw failure();
            sealed = true;
            checkDeadline(deadline);
            snapshot = List.copyOf(captured);
        }
        var cancelled = new AtomicBoolean();
        var task = new FutureTask<Void>(() -> { writer.write(snapshot, deadline); return null; });
        Thread active = start(task);
        try {
            task.get(Math.max(1, deadline - System.nanoTime()), TimeUnit.NANOSECONDS);
            // Future.get may return an already completed result despite a pending interrupt.
            checkDeadline(deadline);
            var stdout = System.out;
            task = new FutureTask<Void>(() -> {
                checkConfirmation(deadline, cancelled);
                // PrintStream suppresses IOExceptions; flush/checkError can themselves block.
                stdout.flush();
                if (stdout.checkError()) throw failure();
                checkConfirmation(deadline, cancelled);
                // Use the original descriptor's position (reopening /proc/self/fd/1 would
                // allow later ordinary stdout writes to overwrite an appended confirmation).
                // Do not close on success: this borrows stdout. Interrupting a blocked channel
                // write closes stdout, which is acceptable only in this opt-in close path.
                var channel = new FileOutputStream(FileDescriptor.out).getChannel();
                checkConfirmation(deadline, cancelled);
                var confirmation = ByteBuffer.wrap(("WUT_PLANNER_EVIDENCE_OK," + snapshot.size() + "\n")
                        .getBytes(StandardCharsets.US_ASCII));
                while (confirmation.hasRemaining()) {
                    checkConfirmation(deadline, cancelled);
                    channel.write(confirmation);
                }
                checkConfirmation(deadline, cancelled);
                return null;
            });
            active = start(task);
            task.get(Math.max(1, deadline - System.nanoTime()), TimeUnit.NANOSECONDS);
            checkDeadline(deadline);
            complete = true;
        } catch (InterruptedException interrupted) {
            cancel(task, active, cancelled);
            Thread.currentThread().interrupt();
            throw failure();
        } catch (Exception failed) {
            cancel(task, active, cancelled);
            throw failure();
        }
    }

    private static Thread start(Runnable task) {
        Thread thread = new Thread(task, "planner-evidence");
        thread.setDaemon(true);
        thread.start();
        return thread;
    }

    private static void cancel(FutureTask<Void> task, Thread active, AtomicBoolean cancelled) {
        cancelled.set(true);
        task.cancel(false);
        // InterruptibleChannel's interrupt hook may itself wait for native I/O/close.
        // Never execute that hook on the bounded close caller. One sealed export has
        // at most one cancellation thread, no executor or pending-task queue.
        start(active::interrupt);
    }

    private static void checkConfirmation(long deadline, AtomicBoolean cancelled) {
        if (cancelled.get()) throw failure();
        checkDeadline(deadline);
    }

    private static void checkDeadline(long deadline) {
        if (Thread.currentThread().isInterrupted() || deadline - System.nanoTime() <= 0) throw failure();
    }

    private static void writeArtifact(List<PlannerCli.ExecutionEvent> events, long deadline) throws Exception {
        checkDeadline(deadline);
        try (var channel = Files.newByteChannel(Path.of("planner-events.csv"),
                EnumSet.of(StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE),
                PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------")));
             var output = new BufferedWriter(new OutputStreamWriter(Channels.newOutputStream(channel), StandardCharsets.US_ASCII))) {
            output.write(HEADER);
            for (var event : events) {
                checkDeadline(deadline);
                output.write(event.sequence() + "," + event.nanoTime() + "," + event.leaseId() + "," + event.action()
                        + "," + event.occupied() + "," + event.waiting() + "," + event.executing() + "," + event.outcome() + "\n");
            }
            output.flush();
            checkDeadline(deadline);
            output.write("END," + events.size() + "\n");
        }
        checkDeadline(deadline);
    }

    private static IllegalStateException failure() { return new IllegalStateException("Planner execution evidence failed"); }
}
