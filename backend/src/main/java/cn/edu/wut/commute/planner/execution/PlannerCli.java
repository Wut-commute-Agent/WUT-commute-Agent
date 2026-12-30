package cn.edu.wut.commute.planner.execution;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.Objects;
import java.util.Set;
import java.util.concurrent.*;
import java.util.concurrent.locks.ReentrantLock;
import java.util.function.BooleanSupplier;
import cn.edu.wut.commute.planner.PlannerTransport;
import cn.edu.wut.commute.planner.ExecutionChecks;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Owns the planner's process lifetime. Queries can only lease an already-ready worker. */
public final class PlannerCli<T> implements PlannerTransport<T> {
    private static final Logger LOG = LoggerFactory.getLogger(PlannerCli.class);
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final int MAX_OUTPUT_BYTES = 1024 * 1024;
    private static final int MAX_INPUT_BYTES = 64 * 1024;
    public enum State { NEW, STARTING, READY, CLEANING, RECOVERING, FAILED, CLOSING, CLOSED }
    public record Status(boolean ready, String mode, State state, Long handshakeMs) {}

    private final Path executable;
    private final Path graph;
    private final PlannerSettings settings;
    private final BooleanSupplier snapshotAvailable;
    private final ExecutionChecks<T> checks;
    private final java.util.function.LongSupplier queryClock;
    @FunctionalInterface interface ProcessStarter { Process start(boolean persistent) throws IOException; }
    private final ProcessStarter processStarter;
    private final java.util.function.Function<Path, PlannerProcessGroup.ExecutableProbe> executableProbe;
    private final Semaphore slots;
    record ExecutionEvent(long sequence, long nanoTime, long leaseId, String action,
                          int occupied, int waiting, int executing, String outcome) {}

    private final PlannerExecutionEvidence evidence = new PlannerExecutionEvidence();
    private final java.util.ArrayDeque<Lease> waiting = new java.util.ArrayDeque<>();
    private final PlannerExecutionMetrics metrics = new PlannerExecutionMetrics();
    PlannerExecutionMetrics.Snapshot metrics() { return metrics.snapshot(); }
    private long eventSequence;
    private long leaseSequence;
    private int executing;
    private Lease active;
    private boolean cliQuarantined; // guarded by lifecycleGuard; no admission across failed CLI cleanup

    /** Local bounded diagnostics seam. A gap in sequence means older events were evicted. */
    java.util.List<ExecutionEvent> eventsAfter(long sequence) {
        synchronized (lifecycleGuard) {
            return evidence.after(sequence);
        }
    }

    private final class Lease {
        final long id = ++leaseSequence;
        final long deadline;
        final long admittedAt;
        long startedAt;
        final PersistentWorker generation = worker;
        boolean running;
        boolean released;
        boolean failed;
        Unavailability unavailability = Unavailability.GENERAL;
        String outcome = "pending";
        Lease(long deadline, long admittedAt) { this.deadline = deadline; this.admittedAt = admittedAt; }
        long remaining() { return deadline - queryClock.getAsLong(); }
    }

    // All queue transitions, admission numbering and event numbering share this monitor.
    private void event(Lease lease, String action) { event(lease.id, action, lease.outcome); }

    private void event(long leaseId, String action, String outcome) {
        metrics.occupancy(settings.capacity() - slots.availablePermits(), waiting.size(), executing);
        evidence.record(new ExecutionEvent(++eventSequence, System.nanoTime(), leaseId, action,
                settings.capacity() - slots.availablePermits(), waiting.size(), executing, outcome));
    }

    private void finish(Lease lease, String outcome) {
        if (!lease.outcome.equals("pending")) return;
        lease.outcome = outcome;
        long finishedAt = queryClock.getAsLong();
        metrics.completed(outcome, (lease.running ? lease.startedAt : finishedAt) - lease.admittedAt,
                lease.running ? finishedAt - lease.startedAt : null, finishedAt - lease.admittedAt);
        event(lease, "FINISHED");
    }

    private void release(Lease lease) {
        synchronized (lifecycleGuard) {
            if (lease.released) return;
            releaseSeat(lease);
            // Reserve the execution seat before another admission can occupy it as a waiter.
            // An expired head must never receive a STARTED event or reach the worker.
            while (active == null && !waiting.isEmpty() && !closing
                    && (!settings.persistent() || state == State.READY)) {
                Lease next = waiting.peekFirst();
                if (!next.outcome.equals("pending")) {
                    releaseSeat(next);
                } else if (next.remaining() > 0) {
                    activate(next);
                    event(next, "STARTED");
                } else {
                    finish(next, "timeout");
                    releaseSeat(next);
                }
            }
            lifecycleGuard.notifyAll();
        }
    }

    private void releaseSeat(Lease lease) {
        lease.released = true;
        waiting.remove(lease);
        if (lease.running) executing--;
        if (active == lease) active = null;
        slots.release();
        event(lease, "RELEASED");
    }

    private void failWaiting() {
        while (!waiting.isEmpty()) {
            Lease lease = waiting.peekFirst();
            lease.failed = true;
            lease.unavailability = unavailableReason();
            finish(lease, lease.remaining() <= 0 ? "timeout" : "unavailable");
            release(lease);
        }
    }
    private final Object lifecycleGuard = new Object();
    private final PlannerRecoveryPolicy recovery;
    private final ReentrantLock workerLock = new ReentrantLock();
    private final ScheduledExecutorService lifecycle = Executors.newSingleThreadScheduledExecutor(task -> daemon(task, "planner-lifecycle"));
    private final ScheduledExecutorService cleanup = Executors.newSingleThreadScheduledExecutor(task -> daemon(task, "planner-cleanup"));
    private final ScheduledExecutorService sampling = Executors.newSingleThreadScheduledExecutor(task -> daemon(task, "planner-resource"));
    // Potentially blocking OS termination/probing must never occupy the cleanup supervisor.
    private final ExecutorService termination = new ThreadPoolExecutor(1, 1, 0, TimeUnit.MILLISECONDS,
            new ArrayBlockingQueue<>(1), task -> daemon(task, "planner-termination"), new ThreadPoolExecutor.AbortPolicy());
    private volatile State state = State.NEW;
    private volatile boolean closing;
    private boolean samplingStarted;
    private boolean recovering; // guarded by lifecycleGuard; retained across restart handshakes
    private final java.util.function.Function<java.util.List<Process>, PlannerResourceSampler.Sample> resourceProbe;
    private volatile Long handshakeMs;
    private volatile PersistentWorker worker;
    private final Set<Execution> executions = ConcurrentHashMap.newKeySet();
    private final ExecutorService cliIo;

    public PlannerCli(Path executable, Path graph, boolean persistent, BooleanSupplier snapshotAvailable, ExecutionChecks<T> checks) {
        this(executable, graph, new PlannerSettings("", "", persistent ? "persistent" : "cli",
                PlannerSettings.defaults().startupTimeout(), PlannerSettings.defaults().shutdownTimeout(),
                MAX_INPUT_BYTES, MAX_OUTPUT_BYTES, 10), snapshotAvailable, checks);
    }

    public PlannerCli(Path executable, Path graph, PlannerSettings settings,
                      BooleanSupplier snapshotAvailable, ExecutionChecks<T> checks) {
        this(executable, graph, settings, snapshotAvailable, checks, System::nanoTime);
    }

    PlannerCli(Path executable, Path graph, PlannerSettings settings, BooleanSupplier snapshotAvailable,
               ExecutionChecks<T> checks, java.util.function.LongSupplier queryClock) {
        this(executable, graph, settings, snapshotAvailable, checks, queryClock, null);
    }

    /** OS process boundary, also permits controlled native fault fixtures without replacing I/O. */
    PlannerCli(Path executable, Path graph, PlannerSettings settings, BooleanSupplier snapshotAvailable,
               ExecutionChecks<T> checks, java.util.function.LongSupplier queryClock, ProcessStarter processStarter) {
        this(executable, graph, settings, snapshotAvailable, checks, queryClock, processStarter,
                PlannerProcessGroup::probeExecutable);
    }

    /** Startup file-probe boundary; production always uses the real executable preflight. */
    PlannerCli(Path executable, Path graph, PlannerSettings settings, BooleanSupplier snapshotAvailable,
               ExecutionChecks<T> checks, java.util.function.LongSupplier queryClock, ProcessStarter processStarter,
               java.util.function.Function<Path, PlannerProcessGroup.ExecutableProbe> executableProbe) {
        this(executable, graph, settings, snapshotAvailable, checks, queryClock, processStarter,
                executableProbe, PlannerResourceSampler::sample);
    }

    /** OS resource observation boundary; never replaces execution, recovery or process cleanup. */
    PlannerCli(Path executable, Path graph, PlannerSettings settings, BooleanSupplier snapshotAvailable,
               ExecutionChecks<T> checks, java.util.function.LongSupplier queryClock, ProcessStarter processStarter,
               java.util.function.Function<Path, PlannerProcessGroup.ExecutableProbe> executableProbe,
               java.util.function.Function<java.util.List<Process>, PlannerResourceSampler.Sample> resourceProbe) {
        this.resourceProbe = Objects.requireNonNull(resourceProbe);
        this.queryClock = Objects.requireNonNull(queryClock);
        this.executableProbe = Objects.requireNonNull(executableProbe);
        this.executable = executable.toAbsolutePath();
        this.graph = graph.toAbsolutePath();
        this.processStarter = processStarter != null ? processStarter : persistent -> persistent
                ? PlannerProcessGroup.startServe(this.executable, this.graph)
                : PlannerProcessGroup.start(this.executable, this.graph);
        this.settings = Objects.requireNonNull(settings);
        this.recovery = new PlannerRecoveryPolicy(settings);
        this.snapshotAvailable = Objects.requireNonNull(snapshotAvailable);
        this.checks = Objects.requireNonNull(checks);
        slots = new Semaphore(settings.capacity());
        // One executing lease: one parent task and at most two pipe tasks.
        cliIo = settings.persistent() ? null : new ThreadPoolExecutor(3, 3,
                0, TimeUnit.MILLISECONDS, new ArrayBlockingQueue<>(3),
                task -> daemon(task, "planner-cli-io"), new ThreadPoolExecutor.AbortPolicy());
    }

    private static Thread daemon(Runnable task, String name) {
        Thread thread = new Thread(task, name);
        thread.setDaemon(true);
        return thread;
    }

    private boolean preconditions() {
        return PlannerProcessGroup.available() && PlannerProcessGroup.executableAvailable(executable)
                && snapshotAvailable.getAsBoolean();
    }

    private static final class ConfigurationFailure extends IOException { }

    private Void requireStartupConfiguration() throws IOException {
        if (!snapshotAvailable.getAsBoolean() || !PlannerProcessGroup.available()) throw new ConfigurationFailure();
        if (executableProbe.apply(executable) != PlannerProcessGroup.ExecutableProbe.AVAILABLE) {
            // Revalidate a failed observation: replacement may restore OR remove the
            // program. Only positive evidence of unusability may stop recovery.
            if (executableProbe.apply(executable) == PlannerProcessGroup.ExecutableProbe.UNUSABLE)
                throw new ConfigurationFailure();
            throw new UnavailableException();
        }
        return null;
    }

    public boolean available() {
        if (closing) return false;
        if (!settings.persistent()) {
            boolean configured = preconditions();
            synchronized (lifecycleGuard) { return !closing && !cliQuarantined && configured; }
        }
        synchronized (lifecycleGuard) {
            PersistentWorker current = worker;
            return state == State.READY && current != null && !current.isolationLost
                    && current.process != null && current.process.isAlive();
        }
    }

    /** Only a snapshot: never starts, recovers, sends input, or acquires planning capacity. */
    public Status status() {
        if (!settings.persistent()) {
            boolean ready = !closing && preconditions();
            synchronized (lifecycleGuard) {
                return new Status(!closing && !cliQuarantined && ready, settings.mode(), closing ? state
                        : (cliQuarantined ? State.CLEANING : (ready ? State.READY : State.FAILED)), null);
            }
        }
        synchronized (lifecycleGuard) {
            PersistentWorker current = worker;
            boolean live = current != null && !current.isolationLost && current.process != null && current.process.isAlive();
            State observed = state == State.READY && !live ? State.CLEANING : state;
            return new Status(!closing && observed == State.READY, settings.mode(), observed, handshakeMs);
        }
    }

    /** Application-edge lifecycle hook, intentionally separate from construction and querying. */
    public void start() {
        synchronized (lifecycleGuard) {
            if (closing || state != State.NEW) return;
            if (!samplingStarted) {
                samplingStarted = true;
                sampling.scheduleWithFixedDelay(this::sampleResources, 0, 1, TimeUnit.SECONDS);
            }
            if (!settings.persistent()) { state = State.NEW; return; }
            state = State.STARTING;
            lifecycle.execute(this::prepare);
            lifecycle.scheduleWithFixedDelay(this::observeExit, 100, 100, TimeUnit.MILLISECONDS);
        }
    }

    private void sampleResources() {
        if (closing) return;
        var roots = new java.util.ArrayList<Process>();
        PersistentWorker current = worker;
        if (current != null && current.process != null) roots.add(current.process);
        for (Execution execution : executions) if (execution.process != null) roots.add(execution.process);
        PlannerResourceSampler.Sample observed;
        try { observed = resourceProbe.apply(java.util.List.copyOf(roots)); }
        catch (RuntimeException unavailable) { observed = new PlannerResourceSampler.Sample(null, null, false); }
        synchronized (lifecycleGuard) {
            if (!closing) {
                metrics.resources(observed);
                // Only apply a failed observation to the generation actually scanned.
                if (!observed.isolationAvailable() && current != null && worker == current) {
                    current.isolationLost = true;
                    failWaiting(); // No lease may cross this observation into a replacement generation.
                }
            }
        }
    }

    private void prepare() {
        PersistentWorker current;
        synchronized (lifecycleGuard) {
            if (closing || worker != null) return;
            current = new PersistentWorker();
            metrics.starting();
            worker = current;
            state = State.STARTING;
            handshakeMs = null;
        }
        long started = System.nanoTime();
        LOG.info("planner lifecycle=STARTING mode=persistent");
        long deadline = started + settings.startupTimeout().toNanos();
        try {
            PersistentWorker.await(current.io.submit(this::requireStartupConfiguration), deadline);
            current.start(deadline);
            synchronized (lifecycleGuard) {
                if (closing) return;
                if (deadline - System.nanoTime() <= 0) throw new TimeoutException();
                if (current.isolationLost || current.process == null || !current.process.isAlive())
                    throw new UnavailableException();
                handshakeMs = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
                state = State.READY;
                recovery.ready(current, System.nanoTime());
                LOG.info("planner lifecycle=READY mode=persistent graph_version={} handshake_ms={}", current.graphVersion, handshakeMs);
            }
        } catch (IOException | TimeoutException | InterruptedException | RuntimeException failure) {
            retire(current, null, !(failure instanceof ConfigurationFailure));
            LOG.info("planner lifecycle=start_failed mode=persistent category={} elapsed_ms={}",
                    failure instanceof ConfigurationFailure ? "configuration" : failure instanceof TimeoutException ? "timeout" : "unavailable", TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started));
        }
    }

    private void observeExit() {
        PersistentWorker current;
        synchronized (lifecycleGuard) {
            current = worker;
            if (closing || state != State.READY || current == null || current.process == null) return;
            // Stability is independent of idle execution capacity. A late death probe
            // never counts as alive, and probe latency must not extend the observation.
            long observedAt = System.nanoTime();
            boolean alive = current.process.isAlive();
            recovery.observe(current, observedAt, alive && !current.isolationLost);
            if (alive && !current.isolationLost) return;
        }
        // Only retirement needs the idle lease. Release lifecycleGuard before taking
        // workerLock, preserving the execution path's workerLock -> lifecycleGuard order.
        if (!workerLock.tryLock()) return;
        try {
            synchronized (lifecycleGuard) {
                if (!closing && state == State.READY && worker == current
                        && (!current.process.isAlive() || current.isolationLost))
                    retire(current, null, true);
            }
        } finally { workerLock.unlock(); }
    }

    private void retire(PersistentWorker current, Lease deferredRelease, boolean recoverable) {
        synchronized (lifecycleGuard) {
            if (current.retiring) return;
            current.retiring = true;
            if (!closing && current.process != null && !current.process.isAlive()) metrics.crashed();
            recovery.unavailable();
            if (!closing) {
                recovering = recoverable;
                state = State.CLEANING;
            }
            LOG.info("planner lifecycle={} mode=persistent", state);
            failWaiting();
            current.io.shutdownNow();
            cleanup.execute(() -> reapWorker(current, System.nanoTime(), false, deferredRelease, recoverable));
        }
    }

    /** Capture at the failure point under lifecycleGuard, never at HTTP response time. */
    private Unavailability unavailableReason() {
        if (closing || !settings.persistent()) return Unavailability.GENERAL;
        return switch (state) {
            case NEW, STARTING -> recovering ? Unavailability.RECOVERING : Unavailability.PREPARING;
            case CLEANING -> recovering ? Unavailability.RECOVERING : Unavailability.GENERAL;
            case RECOVERING, READY -> Unavailability.RECOVERING; // READY rejection: the worker has just died.
            default -> Unavailability.GENERAL;
        };
    }

    public T run(byte[] request) throws IOException, InterruptedException, TimeoutException {
        long admittedAt = queryClock.getAsLong();
        long deadline = admittedAt + TimeUnit.SECONDS.toNanos(5);
        if (request.length > settings.maxInputBytes()) {
            metrics.rejected("invalid_response", queryClock.getAsLong() - admittedAt);
            throw new IOException("Planner request limit exceeded");
        }
        Lease lease;
        synchronized (lifecycleGuard) {
            if (closing || cliQuarantined || (settings.persistent() && !available())) {
                event(0, "REJECTED", "unavailable");
                metrics.rejected("unavailable", queryClock.getAsLong() - admittedAt);
                throw new UnavailableException(unavailableReason());
            }
            if (!slots.tryAcquire()) {
                event(0, "REJECTED", "busy");
                metrics.rejected("busy", queryClock.getAsLong() - admittedAt);
                throw new BusyException();
            }
            lease = new Lease(deadline, admittedAt);
            boolean immediate = active == null && waiting.isEmpty();
            if (immediate) activate(lease);
            else waiting.addLast(lease);
            event(lease, "ADMITTED");
            if (immediate) event(lease, "STARTED");
        }
        return settings.persistent() ? runPersistent(request, lease) : runCliWithSlot(request, lease);
    }

    private static String outcome(Exception failure) {
        if (failure instanceof TimeoutException) return "timeout";
        if (failure instanceof InterruptedException) return "cancelled";
        return failure instanceof UnavailableException ? "unavailable" : "invalid_response";
    }

    private void activate(Lease lease) {
        waiting.remove(lease);
        lease.running = true;
        lease.startedAt = queryClock.getAsLong();
        executing++;
        active = lease;
    }

    private void awaitTurn(Lease lease) throws InterruptedException, TimeoutException, UnavailableException {
        synchronized (lifecycleGuard) {
            while (true) {
                if (lease.released && !lease.failed) throw new TimeoutException();
                if (lease.failed) {
                    if (lease.outcome.equals("timeout")) throw new TimeoutException();
                    throw new UnavailableException(lease.unavailability);
                }
                if (closing || (settings.persistent()
                        && (lease.generation != worker || state != State.READY))) throw new UnavailableException(unavailableReason());
                long remaining = lease.remaining();
                if (remaining <= 0) {
                    finish(lease, "timeout");
                    throw new TimeoutException();
                }
                if (lease.running) return;
                try { TimeUnit.NANOSECONDS.timedWait(lifecycleGuard, remaining); }
                catch (InterruptedException cancelled) {
                    // Publish the winning terminal result before fault cleanup can
                    // race in and relabel a timeout/cancellation as unavailable.
                    finish(lease, "cancelled");
                    release(lease); // Remove the terminal waiter atomically; handoff cannot start it later.
                    if (lease.outcome.equals("timeout")) throw new TimeoutException();
                    if (lease.outcome.equals("unavailable")) throw new UnavailableException(lease.unavailability);
                    throw cancelled;
                }
            }
        }
    }

    public void close() {
        synchronized (lifecycleGuard) {
            if (closing) { evidence.requireComplete(); return; }
            closing = true;
            state = State.CLOSING;
            failWaiting();
        }
        long started = System.nanoTime();
        long deadline = started + settings.shutdownTimeout().toNanos();
        lifecycle.shutdownNow();
        sampling.shutdownNow();
        // Reserve part of the window for forced termination and exit confirmation.
        long reserve = Math.min(TimeUnit.SECONDS.toNanos(1), settings.shutdownTimeout().toNanos() / 4);
        boolean leased = false;
        try {
            if (settings.persistent()) {
                leased = workerLock.tryLock(Math.max(1, deadline - System.nanoTime() - reserve), TimeUnit.NANOSECONDS);
            } else {
                while (slots.availablePermits() != settings.capacity() && System.nanoTime() < deadline - reserve)
                    TimeUnit.MILLISECONDS.sleep(5);
            }
        } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        forceStop();
        if (leased) workerLock.unlock();
        try {
            while (!quiescent() && System.nanoTime() < deadline) {
                forceStop();
                TimeUnit.MILLISECONDS.sleep(5);
            }
        } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        if (quiescent()) {
            state = State.CLOSED;
            metrics.resources(new PlannerResourceSampler.Sample(0, 0L));
            termination.shutdown();
            cleanup.shutdown();
            try { cleanup.awaitTermination(Math.max(1, deadline - System.nanoTime()), TimeUnit.NANOSECONDS); }
            catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        } else {
            LOG.error("planner lifecycle=close_unconfirmed");
            cleanup.execute(this::finishClose);
        }
        evidence.finish(deadline, state == State.CLOSED);
        LOG.info("planner lifecycle={} close_ms={}", state, TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started));
    }

    private void forceStop() {
        PersistentWorker current = worker;
        if (current != null) { current.cleanupConfirmed(); current.io.shutdownNow(); }
        for (Execution execution : executions) {
            execution.cancel();
            execution.cleanupConfirmed();
        }
        if (cliIo != null) cliIo.shutdown();
    }

    private boolean quiescent() {
        PersistentWorker current = worker;
        return lifecycle.isTerminated() && sampling.isTerminated() && slots.availablePermits() == settings.capacity() && executions.isEmpty()
                && (cliIo == null || cliIo.isTerminated())
                && (current == null || (current.io.isTerminated() && current.cleanupConfirmed()));
    }

    private void finishClose() {
        forceStop();
        if (quiescent()) {
            state = State.CLOSED;
            metrics.resources(new PlannerResourceSampler.Sample(0, 0L));
            termination.shutdown();
            LOG.info("planner lifecycle=CLOSED");
            cleanup.shutdown();
        } else cleanup.schedule(this::finishClose, 25, TimeUnit.MILLISECONDS);
    }

    private T runPersistent(byte[] request, Lease lease) throws IOException, InterruptedException, TimeoutException {
        boolean asyncRelease = false;
        PersistentWorker leased = null;
        try {
            awaitTurn(lease);
            long remaining = lease.remaining();
            if (remaining <= 0 || !workerLock.tryLock(remaining, TimeUnit.NANOSECONDS)) throw new TimeoutException();
            try {
                if (lease.remaining() <= 0) throw new TimeoutException();
                synchronized (lifecycleGuard) {
                    if (!available() || lease.generation != worker) throw new UnavailableException(unavailableReason());
                }
                leased = lease.generation;
                if (!awaitLease(leased.io.submit(leased::preconditions), lease)) throw new UnavailableException();
                // The lease covers pre-send checks, communication, protocol policy AND final snapshot verification.
                T result = leased.execute(request, lease);
                if (lease.remaining() <= 0) throw new TimeoutException();
                synchronized (lifecycleGuard) {
                    if (lease.generation != worker || leased.retiring || leased.isolationLost
                            || !leased.process.isAlive()) throw new UnavailableException(unavailableReason());
                    finish(lease, "success");
                }
                return result;
            } catch (IOException | TimeoutException | InterruptedException | RejectedExecutionException failure) {
                if (leased != null) {
                    synchronized (lifecycleGuard) {
                        if (!leased.retiring) {
                            asyncRelease = true;
                            finish(lease, outcome(failure));
                            retire(leased, lease, true);
                        }
                    }
                }
                if (failure instanceof RejectedExecutionException) throw new UnavailableException();
                throw failure;
            } finally { workerLock.unlock(); }
        } catch (IOException | TimeoutException | InterruptedException | RuntimeException failure) {
            synchronized (lifecycleGuard) { finish(lease, outcome(failure)); }
            throw failure;
        } finally { if (!asyncRelease) release(lease); }
    }

    private void reapWorker(PersistentWorker current, long started, boolean alerted, Lease deferredRelease, boolean recoverable) {
        try {
            current.cleanupConfirmed(); // Initiate termination even while I/O is blocked.
            if (current.io.isTerminated() && current.cleanupConfirmed()) {
                if (deferredRelease != null) release(deferredRelease);
                synchronized (lifecycleGuard) {
                    if (worker == current) worker = null;
                    if (!closing) {
                        state = recoverable ? State.RECOVERING : State.FAILED;
                        if (recoverable) {
                            long delay = recovery.nextDelayNanos();
                            LOG.info("planner lifecycle=RECOVERING delay_ms={}", TimeUnit.NANOSECONDS.toMillis(delay));
                            lifecycle.schedule(this::prepare, delay, TimeUnit.NANOSECONDS);
                        }
                    }
                }
                if (alerted) LOG.info("planner lifecycle=cleanup_recovered");
                return;
            }
        } catch (RuntimeException ignored) { /* Retain quarantine when exit cannot be confirmed. */ }
        boolean warned = cleanupWarning(started, alerted);
        cleanup.schedule(() -> reapWorker(current, started, warned, deferredRelease, recoverable), 25, TimeUnit.MILLISECONDS);
    }

    private boolean cleanupWarning(long started, boolean alerted) {
        if (!alerted && System.nanoTime() - started >= TimeUnit.SECONDS.toNanos(1)) {
            LOG.error("planner lifecycle=cleanup_unconfirmed slot=quarantined");
            return true;
        }
        return alerted;
    }

    private T runCliWithSlot(byte[] request, Lease lease) throws IOException, InterruptedException, TimeoutException {
        Execution execution = null;
        try {
            awaitTurn(lease);
            synchronized (lifecycleGuard) {
                if (closing) throw new UnavailableException();
                execution = new Execution();
                executions.add(execution);
            }
            Execution owned = execution;
            T result = awaitLease(owned.submit(() -> owned.execute(request, lease)), lease);
            if (lease.remaining() <= 0) throw new TimeoutException();
            synchronized (lifecycleGuard) { finish(lease, "success"); }
            return result;
        } catch (IOException | TimeoutException | InterruptedException | RuntimeException failure) {
            synchronized (lifecycleGuard) {
                finish(lease, outcome(failure));
                // A failed executing CLI lease is a generation boundary too. Waiting
                // callers must not silently run on a replacement process after cleanup.
                if (execution != null) {
                    if (!closing && execution.process != null && !execution.process.isAlive()
                            && execution.process.exitValue() != 0) metrics.crashed();
                    cliQuarantined = true;
                    failWaiting();
                }
            }
            throw failure;
        } finally {
            if (execution == null) release(lease);
            else {
                execution.cancel();
                Execution owned = execution;
                cleanup.execute(() -> reap(owned, System.nanoTime(), false, lease));
            }
        }
    }

    private void reap(Execution execution, long started, boolean alerted, Lease lease) {
        try {
            execution.cleanupConfirmed(); // Initiate termination before waiting for communication exit.
            // No task can publish a late process after idle; confirm that final process
            // identity only after this barrier, never from an earlier null snapshot.
            if (execution.idle() && execution.cleanupConfirmed()) {
                synchronized (lifecycleGuard) {
                    executions.remove(execution);
                    cliQuarantined = false;
                    release(lease);
                }
                return;
            }
        } catch (RuntimeException ignored) { /* Keep this slot until process and I/O exit are confirmed. */ }
        boolean overdue = !alerted && System.nanoTime() - started >= TimeUnit.SECONDS.toNanos(1);
        if (overdue) {
            synchronized (lifecycleGuard) {
                // One threshold decision governs isolation AND warning; a second clock
                // sample must not set alerted while leaving successful CLI admission open.
                cliQuarantined = true;
                failWaiting();
            }
            LOG.error("planner lifecycle=cleanup_unconfirmed slot=quarantined");
        }
        boolean warned = alerted || overdue;
        cleanup.schedule(() -> reap(execution, started, warned, lease), 25, TimeUnit.MILLISECONDS);
    }

    private <V> V awaitLease(Future<V> future, Lease lease) throws IOException, InterruptedException, TimeoutException {
        long remaining = lease.remaining();
        if (remaining <= 0) throw new TimeoutException();
        // Future's timed wait uses real elapsed time; never grant a fresh stage budget.
        return PersistentWorker.await(future, System.nanoTime() + remaining);
    }

    /** Exactly two producers per exchange; failures wake the same deadline-bound wait as success. */
    private void awaitPipes(BlockingQueue<? extends Future<?>> completed, Lease lease)
            throws IOException, InterruptedException, TimeoutException {
        for (int direction = 0; direction < 2; direction++) {
            long remaining = lease.remaining();
            if (remaining <= 0) throw new TimeoutException();
            Future<?> finished = completed.poll(remaining, TimeUnit.NANOSECONDS);
            if (finished == null) throw new TimeoutException();
            awaitLease(finished, lease);
        }
    }

    private class ManagedProcess {
        volatile Process process;
        final Set<ProcessHandle> descendants = ConcurrentHashMap.newKeySet();
        private Future<StopResult> stopAttempt;
        private record StopResult(Process process, boolean stopped) {}

        synchronized boolean cleanupConfirmed() {
            if (stopAttempt != null) {
                if (!stopAttempt.isDone()) return false;
                try {
                    StopResult result = stopAttempt.get();
                    // Startup may still publish its process after an earlier null snapshot.
                    if (result.process() == process && result.stopped()) return true;
                } catch (ExecutionException ignored) { /* Keep quarantine and retry at the bounded supervisor cadence. */ }
                catch (InterruptedException interrupted) { Thread.currentThread().interrupt(); return false; }
            }
            stopAttempt = termination.submit(() -> {
                Process observed = process;
                stop();
                return new StopResult(observed, !alive());
            });
            return false;
        }

        void stop() {
            Process running = process;
            if (running == null) return;
            running.descendants().forEach(descendants::add);
            try { descendants.addAll(PlannerProcessGroup.members(running.pid())); }
            catch (IOException ignored) { /* alive() retains quarantine when the snapshot is unavailable. */ }
            descendants.forEach(handle -> { if (handle.isAlive()) handle.destroyForcibly(); });
            if (running.isAlive()) running.destroyForcibly();
        }
        boolean alive() {
            Process running = process;
            if (running == null) return false;
            try {
                return running.isAlive() || descendants.stream().anyMatch(ProcessHandle::isAlive)
                        || !PlannerProcessGroup.members(running.pid()).isEmpty();
            } catch (IOException e) { return true; }
        }
    }

    private final class Execution extends ManagedProcess {
        volatile boolean cancelled;
        private int tasks;
        private final Set<Thread> runningTasks = new java.util.HashSet<>();
        synchronized boolean idle() { return tasks == 0; }
        synchronized void cancel() {
            if (cancelled) return;
            cancelled = true;
            // Registration/removal and interruption share a monitor. A pooled thread
            // cannot move to another lease before this interruption has completed.
            runningTasks.forEach(Thread::interrupt);
        }
        synchronized <V> Future<V> submit(Callable<V> task) { return submit(task, null); }
        synchronized <V> Future<V> submit(Callable<V> task, BlockingQueue<Future<?>> completed) {
            if (cancelled) throw new RejectedExecutionException();
            tasks++;
            var result = new CompletableFuture<V>();
            if (completed != null) result.whenComplete((value, failure) -> completed.add(result));
            try {
                cliIo.execute(() -> {
                    try {
                        synchronized (Execution.this) {
                            if (cancelled) throw new UnavailableException();
                            runningTasks.add(Thread.currentThread());
                        }
                        result.complete(task.call());
                    } catch (Throwable failure) { result.completeExceptionally(failure); }
                    finally {
                        synchronized (Execution.this) {
                            runningTasks.remove(Thread.currentThread());
                            tasks--;
                        }
                    }
                });
                return result;
            } catch (RuntimeException failure) { tasks--; throw failure; }
        }
        T execute(byte[] request, Lease lease) throws Exception {
            if (!preconditions()) throw new UnavailableException();
            if (lease.remaining() <= 0) throw new TimeoutException();
            if (cancelled || closing) throw new UnavailableException();
            try { process = processStarter.start(false); }
            catch (IOException e) { throw new UnavailableException(); }
            if (cancelled || closing) throw new UnavailableException();
            var completed = new ArrayBlockingQueue<Future<?>>(2);
            submit(() -> {
                if (lease.remaining() <= 0) throw new TimeoutException();
                if (cancelled) throw new UnavailableException();
                try (var stream = process.getOutputStream()) { stream.write(request); }
                return null;
            }, completed);
            Future<byte[]> output = submit(() -> {
                try (var stream = process.getInputStream(); var bytes = new ByteArrayOutputStream()) {
                    byte[] buffer = new byte[8192];
                    int count;
                    while ((count = stream.read(buffer)) != -1) {
                        if (bytes.size() + count > settings.maxOutputBytes()) throw new IOException("Planner output limit exceeded");
                        bytes.write(buffer, 0, count);
                    }
                    return bytes.toByteArray();
                }
            }, completed);
            // Parent exit is not pipe completion: descendants can retain either descriptor.
            awaitPipes(completed, lease);
            long remaining = lease.remaining();
            if (remaining <= 0 || !process.waitFor(remaining, TimeUnit.NANOSECONDS)) throw new TimeoutException();
            JsonNode parsed = JSON.readTree(awaitLease(output, lease));
            if (process.exitValue() != 0) throw new IOException("Invalid planner exit");
            T result = checks.result(parsed, JSON.readTree(request));
            if (!preconditions()) throw new UnavailableException();
            return result;
        }
    }

    private final class PersistentWorker extends ManagedProcess {
        final ExecutorService io = new ThreadPoolExecutor(2, 2, 0, TimeUnit.MILLISECONDS,
                new ArrayBlockingQueue<>(2), task -> daemon(task, "planner-persist-io"), new ThreadPoolExecutor.AbortPolicy());
        private boolean retiring; // guarded by lifecycleGuard; exactly one cleanup owner
        private String graphVersion;
        private PlannerProcessGroup.Identity identity;
        private volatile boolean isolationLost;
        private OutputStream stdin;
        private BufferedInputStream stdout;

        boolean preconditions() {
            try {
                return !isolationLost && identity != null && PlannerProcessGroup.executableAvailable(executable)
                        && snapshotAvailable.getAsBoolean() && !isolationLost
                        && identity.equals(PlannerProcessGroup.identity(process));
            } catch (IOException | RuntimeException unavailable) { return false; }
        }

        void start(long deadline) throws IOException, InterruptedException, TimeoutException {
            await(io.submit(() -> {
                try { process = processStarter.start(true); }
                catch (IOException e) { throw new UnavailableException(); }
                if (closing) throw new UnavailableException();
                stdin = process.getOutputStream();
                stdout = new BufferedInputStream(process.getInputStream());
                return null;
            }), deadline);
            String ready = await(io.submit(this::readLine), deadline);
            if (ready == null) throw new UnavailableException();
            await(io.submit(() -> {
                try {
                    JsonNode envelope = JSON.readTree(ready);
                    checks.ready(envelope);
                    requireStartupConfiguration();
                    identity = PlannerProcessGroup.identity(process);
                    if (isolationLost) throw new UnavailableException();
                    graphVersion = envelope.path("graph_version").stringValue();
                    metrics.versions(graphVersion, envelope.path("schema_version").isString()
                            ? envelope.path("schema_version").stringValue() : null);
                    return null;
                } catch (tools.jackson.core.JacksonException e) { throw new UnavailableException(); }
            }), deadline);
        }

        T execute(byte[] request, Lease lease) throws IOException, InterruptedException, TimeoutException {
            if (lease.remaining() <= 0) throw new TimeoutException();
            var completed = new ArrayBlockingQueue<Future<Object>>(2);
            var pipes = new ExecutorCompletionService<Object>(io, completed);
            pipes.submit(() -> {
                if (lease.remaining() <= 0) throw new TimeoutException();
                stdin.write(request);
                stdin.write('\n');
                stdin.flush();
                return null;
            });
            Future<Object> read = pipes.submit(() -> {
                String line = readLine();
                if (line == null) throw new IOException("Planner worker closed");
                return line;
            });
            awaitPipes(completed, lease);
            String response = (String) awaitLease(read, lease);
            return awaitLease(io.submit(() -> {
                try {
                    T result = checks.result(JSON.readTree(response), JSON.readTree(request));
                    if (!preconditions()) throw new UnavailableException();
                    return result;
                } catch (tools.jackson.core.JacksonException | IllegalArgumentException e) { throw new IOException("Invalid planner response"); }
            }), lease);
        }

        private static <V> V await(Future<V> future, long deadline) throws IOException, InterruptedException, TimeoutException {
            long remaining = deadline - System.nanoTime();
            if (remaining <= 0) throw new TimeoutException();
            try { return future.get(remaining, TimeUnit.NANOSECONDS); }
            catch (ExecutionException e) {
                if (e.getCause() instanceof IOException failure) throw failure;
                if (e.getCause() instanceof TimeoutException failure) throw failure;
                throw new IOException("Invalid planner response");
            }
        }

        private String readLine() throws IOException {
            var bytes = new ByteArrayOutputStream();
            int value;
            while ((value = stdout.read()) != -1) {
                if (value == '\n') return bytes.toString(StandardCharsets.UTF_8);
                if (bytes.size() + 1 > settings.maxOutputBytes()) throw new IOException("Planner output limit exceeded");
                bytes.write(value);
            }
            if (bytes.size() == 0) return null;
            throw new IOException("Planner worker closed mid-line");
        }
    }
}
