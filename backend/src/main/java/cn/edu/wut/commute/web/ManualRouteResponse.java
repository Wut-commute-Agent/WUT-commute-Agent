package cn.edu.wut.commute.web;

import java.util.List;

/** Public map DTO: deliberately independent of the planner's unbounded JSON document. */
public record ManualRouteResponse(String status, String graphVersion, String best_journey_id,
                                  List<Journey> journeys, Journey fastest_partial, List<String> warnings, Failure error) {
    public record Failure(String code, String message) {}
    public record Journey(String journey_id, String label, String title, boolean is_best, List<String> modes,
                          Summary summary, OnTime on_time, Score score, List<Leg> legs, RoutePath path,
                          WeatherAdjustment weather_adjustment, String confidence, List<String> unverified_conditions) {}
    public record Summary(String depart_at, String arrive_at, int total_minutes, Integer walk_minutes, Integer wait_minutes,
                          Integer ride_minutes, Integer walk_meters, Integer boardings, Integer transfers, Integer cost_cny) {}
    public record OnTime(Double probability, String level, String deadline, String latest_depart_at, List<String> assumptions) {}
    public record Score(double total, java.util.Map<String, Double> breakdown, List<String> reasons) {}
    public record RoutePath(List<String> nodes, List<String> waypoints, List<String> road_names) {}
    public record WeatherAdjustment(boolean applied, double walk_speed_factor, int bus_ride_delay_minutes, List<String> notes) {}
    public record Place(String node_id, String name, Double lon, Double lat) {}
    public record Source(String type, String updated_at) {}
    public record Step(int index, String turn, String direction, String road_name, Double distance_m, Integer minutes, String instruction) {}
    public record Leg(String mode, Place from, Place to, String start_at, String end_at, int minutes,
                      Double distance_m, String confidence, Source source, String notes, List<String> road_names,
                      List<Step> steps, List<List<Double>> geometry, String line_id, String line_name,
                      String vehicle, String direction, List<String> stops) {}
}
