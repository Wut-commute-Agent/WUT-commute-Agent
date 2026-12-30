package cn.edu.wut.httpcontract;

import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

/** Outside application scanning; explicitly installed only by the advice HTTP contract test. */
@RestController
public class UnsafeFailureController {
    public static final String SECRET = "PRIVATE_EXCEPTION /private/path cpp --command jh_aite nh_bohu_zhu";

    @GetMapping("/contract-category/{category}")
    public void category(@org.springframework.web.bind.annotation.PathVariable("category") String category) {
        var failure = new cn.edu.wut.commute.query.QueryFailure(
                cn.edu.wut.commute.query.QueryFailure.Category.valueOf(category));
        failure.initCause(new IllegalStateException(SECRET));
        throw failure;
    }

    @GetMapping("/contract-error-response/{status}")
    public void errorResponse(@org.springframework.web.bind.annotation.PathVariable("status") int status) {
        var code = HttpStatus.valueOf(status);
        var failure = new org.springframework.web.ErrorResponseException(code,
                org.springframework.http.ProblemDetail.forStatusAndDetail(code, SECRET), null);
        failure.getHeaders().set("X-Private-Diagnostic", SECRET);
        failure.getHeaders().set("X-Planner-Backend", SECRET);
        failure.getHeaders().set("X-Graph-Version", SECRET);
        failure.getHeaders().set("X-Request-Id", "PRIVATE_EXCEPTION_ID");
        failure.getHeaders().set("Allow", "POST");
        failure.getHeaders().set("Accept", "application/json");
        throw failure;
    }

    @GetMapping("/contract-unexpected")
    public void unexpected() {
        throw new IllegalStateException(SECRET);
    }

    @GetMapping("/contract-failure")
    public void failure() {
        throw new ResponseStatusException(HttpStatus.BAD_REQUEST, SECRET);
    }
}
