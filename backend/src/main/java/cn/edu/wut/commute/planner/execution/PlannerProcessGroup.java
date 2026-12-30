package cn.edu.wut.commute.planner.execution;

import java.io.IOException;
import java.nio.file.AccessDeniedException;
import java.nio.file.AccessMode;
import java.nio.file.Files;
import java.nio.file.attribute.BasicFileAttributes;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

/** Linux target isolation: an exited parent cannot hide children by reparenting them. */
final class PlannerProcessGroup {
    private static final Path SETSID = Path.of("/usr/bin/setsid");
    private static final Path PROC = Path.of("/proc");

    private PlannerProcessGroup() { }

    static boolean supported() {
        return Files.isExecutable(SETSID) && Files.isDirectory(PROC) && Files.isReadable(PROC.resolve("self/stat"));
    }

    static boolean available() {
        if (!supported()) return false;
        try {
            members(-1); // Verify the kernel snapshot needed to confirm cleanup, not just its mount.
            return true;
        } catch (IOException | RuntimeException e) {
            return false;
        }
    }

    /** Identity is bound to the kernel start tick, not merely a reusable PID or Process wrapper. */
    record Identity(long pid, long startTick) { }

    private record Stat(long pid, String state, long session, long startTick) { }

    private static Stat stat(Path file) throws IOException {
        try {
            String value = Files.readString(file);
            int opening = value.indexOf('(');
            int closing = value.lastIndexOf(')');
            if (opening < 1 || closing <= opening) throw new IOException("Invalid process identity");
            String[] fields = value.substring(closing + 1).trim().split("\\s+");
            return new Stat(Long.parseLong(value.substring(0, opening).trim()), fields[0],
                    Long.parseLong(fields[3]), Long.parseLong(fields[19]));
        } catch (IllegalArgumentException | IndexOutOfBoundsException malformed) {
            throw new IOException("Invalid process identity", malformed);
        }
    }

    /** Real directory enumeration, but no per-process traversal on the resident exchange path. */
    static Identity identity(Process process) throws IOException {
        try {
            if (!supported() || !process.isAlive()) throw new IOException("Planner isolation unavailable");
            try (var entries = Files.newDirectoryStream(PROC)) {
                if (!entries.iterator().hasNext()) throw new IOException("Planner isolation unavailable");
            }
            long pid = process.pid();
            Stat observed = stat(PROC.resolve(Long.toString(pid)).resolve("stat"));
            if (observed.pid() != pid || observed.session() != pid
                    || observed.state().equals("Z") || observed.state().equals("X") || observed.state().equals("x")
                    || !process.isAlive()) throw new IOException("Planner isolation unavailable");
            return new Identity(pid, observed.startTick());
        } catch (RuntimeException unavailable) {
            throw new IOException("Planner isolation unavailable", unavailable);
        }
    }

    static Process start(Path executable, Path graph) throws IOException {
        preflight(executable);
        // No shell, PATH lookup, client-controlled flags or interpolation. setsid execs the
        // planner in a new session whose ID is this direct child's PID on the Linux target.
        return launch(new ProcessBuilder(SETSID.toString(), "--wait", "--", executable.toString(), graph.toString()));
    }

    /** Resident serve worker: same isolation, but the planner stays alive across requests. */
    static Process startServe(Path executable, Path graph) throws IOException {
        preflight(executable);
        return launch(new ProcessBuilder(SETSID.toString(), "--wait", "--", executable.toString(), "--serve", graph.toString()));
    }

    private static Process launch(ProcessBuilder builder) throws IOException {
        var environment = builder.environment();
        environment.clear();
        environment.put("PATH", "/usr/bin:/bin");
        environment.put("LANG", "C.UTF-8");
        environment.put("TZ", "Asia/Shanghai");
        // Discard rather than buffer or synchronously drain arbitrary stderr, including during handshake.
        return builder.redirectError(ProcessBuilder.Redirect.DISCARD).start();
    }

    private static void preflight(Path executable) throws IOException {
        if (!available()) throw new IOException("Planner isolation unavailable");
        if (!executableAvailable(executable)) throw new IOException("Planner executable unavailable");
    }

    enum ExecutableProbe { AVAILABLE, RETRYABLE, UNUSABLE }

    static boolean executableAvailable(Path executable) {
        return probeExecutable(executable) == ExecutableProbe.AVAILABLE;
    }

    /** Preserve missing/unknown observations instead of guessing why a boolean check failed. */
    static ExecutableProbe probeExecutable(Path executable) {
        try {
            if (!Files.readAttributes(executable, BasicFileAttributes.class).isRegularFile())
                return ExecutableProbe.UNUSABLE;
            executable.getFileSystem().provider().checkAccess(executable, AccessMode.EXECUTE);
            // setsid reports exec failures as an exit code, so inspect script interpreters here.
            try (var header = Files.newInputStream(executable)) {
                String first = new String(header.readNBytes(512), java.nio.charset.StandardCharsets.UTF_8);
                if (first.startsWith("#!")) {
                    String interpreter = first.substring(2).stripLeading().split("\\s", 2)[0];
                    if (interpreter.isEmpty()) return ExecutableProbe.UNUSABLE;
                    Path path = Path.of(interpreter);
                    try {
                        if (!Files.readAttributes(path, BasicFileAttributes.class).isRegularFile())
                            return ExecutableProbe.UNUSABLE;
                        path.getFileSystem().provider().checkAccess(path, AccessMode.EXECUTE);
                    } catch (NoSuchFileException missingInterpreter) {
                        return ExecutableProbe.UNUSABLE;
                    }
                }
                return ExecutableProbe.AVAILABLE;
            }
        } catch (AccessDeniedException | java.nio.file.InvalidPathException | SecurityException denied) {
            return ExecutableProbe.UNUSABLE;
        } catch (IOException uncertain) {
            // Includes NoSuchFileException at any program-file operation, including a
            // replacement between readAttributes, X_OK and opening/reading the header.
            return ExecutableProbe.RETRYABLE;
        }
    }

    static List<ProcessHandle> members(long session) throws IOException {
        List<ProcessHandle> handles = new ArrayList<>();
        try (var entries = Files.newDirectoryStream(PROC, "[0-9]*")) {
            for (Path entry : entries) {
                try {
                    Stat observed = stat(entry.resolve("stat"));
                    if (observed.session() == session) {
                        ProcessHandle.of(Long.parseLong(entry.getFileName().toString())).ifPresent(handles::add);
                    }
                } catch (NoSuchFileException ignored) {
                    // A process exited during this kernel snapshot.
                }
            }
        } catch (RuntimeException unavailable) {
            throw new IOException("Planner session enumeration unavailable", unavailable);
        }
        return handles;
    }
}
