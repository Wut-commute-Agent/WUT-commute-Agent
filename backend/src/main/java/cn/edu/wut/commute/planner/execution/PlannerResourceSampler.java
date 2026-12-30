package cn.edu.wut.commute.planner.execution;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashSet;
import java.util.List;

/** Linux observed process-tree RSS, not a hard limit. Called only by isolated periodic sampling. */
final class PlannerResourceSampler {
    record Sample(Integer processes, Long rssBytes, boolean isolationAvailable) {
        Sample(Integer processes, Long rssBytes) { this(processes, rssBytes, true); }
    }

    static Sample sample(List<Process> roots) {
        try {
            var handles = new HashSet<ProcessHandle>();
            for (Process root : roots) {
                try { handles.addAll(PlannerProcessGroup.members(root.pid())); }
                catch (IOException | RuntimeException unavailable) {
                    return new Sample(null, null, false);
                }
                handles.add(root.toHandle());
                root.descendants().forEach(handles::add);
            }
            int count = 0;
            long rss = 0;
            for (ProcessHandle handle : handles) {
                if (!handle.isAlive()) continue;
                try {
                    String status = Files.readString(Path.of("/proc", Long.toString(handle.pid()), "status"));
                    boolean found = false;
                    for (String line : status.split("\n")) {
                        if (line.startsWith("VmRSS:")) {
                            rss = Math.addExact(rss, Math.multiplyExact(Long.parseLong(line.substring(6).trim().split("\\s+")[0]), 1024));
                            found = true;
                            break;
                        }
                    }
                    if (!found) return new Sample(null, null);
                    count++;
                } catch (IOException gone) {
                    if (handle.isAlive()) return new Sample(null, null);
                }
            }
            return new Sample(count, rss);
        } catch (RuntimeException unavailable) {
            return new Sample(null, null);
        }
    }
}
