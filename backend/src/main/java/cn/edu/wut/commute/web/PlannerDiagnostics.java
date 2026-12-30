package cn.edu.wut.commute.web;

import java.io.IOException;
import java.util.Map;
import java.util.UUID;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Component;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;
import org.springframework.web.filter.OncePerRequestFilter;
import org.springframework.web.server.ResponseStatusException;

/** Generated identifiers only: never trust a client supplied ID or log a request body. */
@Component
final class PlannerDiagnostics extends OncePerRequestFilter {
    private static final String ATTRIBUTE = PlannerDiagnostics.class.getName();

    static String requestId() {
        if (RequestContextHolder.getRequestAttributes() instanceof ServletRequestAttributes attrs) {
            Object id = attrs.getRequest().getAttribute(ATTRIBUTE);
            if (id instanceof String value) return value;
        }
        return UUID.randomUUID().toString();
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String id = UUID.randomUUID().toString();
        request.setAttribute(ATTRIBUTE, id);
        response.setHeader("X-Request-Id", id);
        chain.doFilter(request, response);
    }
}

@RestControllerAdvice
final class PlannerErrorHandler {
    private static final org.slf4j.Logger LOG = org.slf4j.LoggerFactory.getLogger(PlannerErrorHandler.class);
    private static final java.util.Set<String> SAFE_UNAVAILABLE_MESSAGES = java.util.Set.of(
            "规划服务正在准备，请稍后重试", "规划服务故障恢复中，请稍后重试");
    private static final java.util.Set<String> SAFE_INPUT_MESSAGES = java.util.Set.of(
            "请填写查询条件", "不支持的查询条件", "查询字段格式错误", "查询格式不正确",
            "请选择起点", "请选择终点", "起点和终点不能为空", "请选择不同的已支持地点",
            "起终点不能相同", "请选择地点目录中的有效地点", "指定到达需要提供时间",
            "请使用北京时间（+08:00）的明确日期时间", "请使用北京时间（+08:00）",
            "到达时间已过期，请选择未来时间", "仅支持未来 72 小时内的到达时间",
            "出发方式只支持现在出发或指定最晚到达", "现在出发的时间值必须为空");

    @ExceptionHandler(cn.edu.wut.commute.query.InputException.class)
    ResponseEntity<Map<String, Object>> invalid(cn.edu.wut.commute.query.InputException failure) {
        String message = switch (failure.reason()) {
            case MISSING_PLACE -> "起点和终点不能为空";
            case SAME_PLACE -> "起终点不能相同";
            case UNKNOWN_PLACE -> "请选择地点目录中的有效地点";
            case MISSING_TIME -> "指定到达需要提供时间";
            case INVALID_TIME -> "请使用北京时间（+08:00）的明确日期时间";
            case BEIJING_TIME_REQUIRED -> "请使用北京时间（+08:00）";
            case EXPIRED -> "到达时间已过期，请选择未来时间";
            case OUTSIDE_WINDOW -> "仅支持未来 72 小时内的到达时间";
            case INVALID_TIME_MODE -> "出发方式只支持现在出发或指定最晚到达";
            case UNEXPECTED_TIME -> "现在出发的时间值必须为空";
        };
        return failure(new PlannerHttpException(org.springframework.http.HttpStatus.BAD_REQUEST, "INVALID_INPUT", message));
    }

    @ExceptionHandler(cn.edu.wut.commute.query.QueryFailure.class)
    ResponseEntity<Map<String, Object>> technical(cn.edu.wut.commute.query.QueryFailure failure) {
        var status = switch (failure.category()) {
            case TIMEOUT -> org.springframework.http.HttpStatus.GATEWAY_TIMEOUT;
            case INVALID_RESPONSE -> org.springframework.http.HttpStatus.BAD_GATEWAY;
            default -> org.springframework.http.HttpStatus.SERVICE_UNAVAILABLE;
        };
        String message = switch (failure.unavailability()) {
            case PREPARING -> "规划服务正在准备，请稍后重试";
            case RECOVERING -> "规划服务故障恢复中，请稍后重试";
            case GENERAL -> null;
        };
        return failure(new PlannerHttpException(status, "PLANNER_" + failure.category().name(), message));
    }

    @ExceptionHandler(org.springframework.http.converter.HttpMessageNotReadableException.class)
    ResponseEntity<Map<String, Object>> unreadableInput() {
        return failure(new ResponseStatusException(org.springframework.http.HttpStatus.BAD_REQUEST, "查询格式不正确"));
    }

    @ExceptionHandler(Exception.class)
    ResponseEntity<Map<String, Object>> unexpected(Exception exception) {
        // Preserve framework statuses (e.g. 404/405/415), but never their input-bearing detail.
        if (exception instanceof org.springframework.web.ErrorResponse error) {
            var response = failure(new ResponseStatusException(error.getStatusCode()));
            // Only status-specific protocol headers may cross this boundary, never diagnostics or IDs.
            String header = switch (error.getStatusCode().value()) {
                case 405 -> org.springframework.http.HttpHeaders.ALLOW;
                case 415 -> org.springframework.http.HttpHeaders.ACCEPT;
                default -> null;
            };
            var builder = ResponseEntity.status(response.getStatusCode());
            if (header != null && error.getHeaders().get(header) != null) {
                builder.header(header, error.getHeaders().get(header).toArray(String[]::new));
            }
            return builder.body(response.getBody());
        }
        // Never pass an unexpected exception (or its cause/message) to the response or logger.
        return failure(new PlannerHttpException(org.springframework.http.HttpStatus.SERVICE_UNAVAILABLE,
                "PLANNER_UNAVAILABLE", null));
    }

    @ExceptionHandler(ResponseStatusException.class)
    ResponseEntity<Map<String, Object>> failure(ResponseStatusException failure) {
        String category = failure instanceof PlannerHttpException classified ? classified.category : switch (failure.getStatusCode().value()) {
            case 400 -> "INVALID_INPUT";
            case 502 -> "PLANNER_INVALID_RESPONSE";
            case 503 -> "PLANNER_UNAVAILABLE";
            case 504 -> "PLANNER_TIMEOUT";
            default -> "REQUEST_FAILED";
        };
        // Fixed, reviewed strings only, not arbitrary exception messages/CLI stderr.
        String message = switch (category) {
            case "INVALID_INPUT" -> failure.getReason() != null && SAFE_INPUT_MESSAGES.contains(failure.getReason())
                    ? failure.getReason() : "请检查查询地点和时间";
            case "PLANNER_BUSY" -> "规划服务繁忙，请稍后重试";
            case "PLANNER_UNAVAILABLE" -> failure.getReason() != null && SAFE_UNAVAILABLE_MESSAGES.contains(failure.getReason())
                    ? failure.getReason() : "规划服务或数据不可用";
            case "PLANNER_TIMEOUT" -> "路线计算超时，请稍后重试";
            case "PLANNER_INTERRUPTED" -> "路线计算已中断，请重试";
            default -> "规划结果异常，请稍后重试";
        };
        String requestId = PlannerDiagnostics.requestId();
        LOG.info("http request_id={} status={} code={}", requestId, failure.getStatusCode().value(), category);
        Map<String, Object> body = new java.util.LinkedHashMap<>();
        body.put("status", "ERROR");
        body.put("code", category);
        body.put("message", message);
        body.put("requestId", requestId);
        // Keep the v1 manual response envelope while also exposing the stable diagnostics fields.
        body.put("error", Map.of("code", category, "message", message));
        return ResponseEntity.status(failure.getStatusCode()).body(body);
    }
}

final class PlannerHttpException extends ResponseStatusException {
    final String category;

    PlannerHttpException(org.springframework.http.HttpStatus status, String category, String message) {
        super(status, message);
        this.category = category;
    }
}
