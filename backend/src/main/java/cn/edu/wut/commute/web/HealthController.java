package cn.edu.wut.commute.web;

import java.util.Map;
import cn.edu.wut.commute.query.QueryFailure;
import cn.edu.wut.commute.query.RuntimeHealth;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
final class HealthController {
    private final RuntimeHealth health;

    HealthController(RuntimeHealth health) { this.health = health; }

    @GetMapping("/api/v1/health")
    public RuntimeHealth.Status health() { return health.status(); }

    @GetMapping("/api/route-queries/readiness")
    public Map<String, Object> readiness() {
        var status = health.status();
        if (!status.dataReady() || !status.plannerReady()) throw new QueryFailure(QueryFailure.Category.UNAVAILABLE);
        return Map.of("ready", true, "backend", "cpp", "graphVersion", status.graphVersion());
    }
}
