package cn.edu.wut.commute.query;

import java.util.List;

public sealed interface PlanningResult {
    List<String> warnings();
    record Planned(String bestJourneyId, List<Journey> journeys, List<String> warnings) implements PlanningResult {
        public Planned {
            journeys = List.copyOf(journeys);
            warnings = List.copyOf(warnings);
            var ids = new java.util.HashSet<String>();
            for (var journey : journeys) {
                if (!ids.add(journey.id())) throw new IllegalArgumentException("Duplicate journey identifier");
            }
            if (!ids.contains(bestJourneyId)) throw new IllegalArgumentException("Missing recommendation");
        }
    }
    /** A fastest estimate is separate from a punctual recommendation; the protocol may omit it. */
    record DeadlineInfeasible(Journey fastestReference, List<String> warnings) implements PlanningResult {
        public DeadlineInfeasible { warnings = List.copyOf(warnings); }
    }
    record NoRoute(List<String> warnings) implements PlanningResult {
        public NoRoute { warnings = List.copyOf(warnings); }
    }
}
