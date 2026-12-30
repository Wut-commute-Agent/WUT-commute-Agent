package cn.edu.wut.commute;

import java.util.Map;
import java.util.Set;
import com.tngtech.archunit.base.DescribedPredicate;
import com.tngtech.archunit.core.domain.JavaClass;
import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import com.tngtech.archunit.core.importer.ImportOption;
import com.tngtech.archunit.library.dependencies.SliceAssignment;
import com.tngtech.archunit.library.dependencies.SliceIdentifier;
import org.junit.jupiter.api.Test;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;
import static com.tngtech.archunit.library.dependencies.SlicesRuleDefinition.slices;
import static org.junit.jupiter.api.Assertions.*;

/** Q18 checks compiled production dependencies, including implementation-to-contract direction. */
class ArchitectureTest {
    private static final String ROOT = "cn.edu.wut.commute.";
    private static final JavaClasses PRODUCTION = new ClassFileImporter()
            .withImportOption(ImportOption.Predefined.DO_NOT_INCLUDE_TESTS).importPackages("cn.edu.wut.commute");

    @Test
    void productionCoverageIsNonEmptyAndIncludesEveryBusinessModule() {
        for (var module : Set.of("query", "web", "catalog", "planner", "planner.execution", "config")) {
            long count = PRODUCTION.stream().filter(c -> c.getPackageName().equals(ROOT + module)
                    || c.getPackageName().startsWith(ROOT + module + ".")).count();
            assertTrue(count > 0, "No production classes imported for " + module);
            System.out.println("ArchUnit production coverage " + module + "=" + count);
        }
        for (var entry : Map.of("query", "RouteQuery", "web", "RouteQueryController", "catalog", "PlaceCatalog",
                "planner", "PlannerAdapter", "planner.execution", "PlannerCli", "config", "QueryConfiguration").entrySet()) {
            assertTrue(PRODUCTION.contain(ROOT + entry.getKey() + "." + entry.getValue()));
        }
        assertTrue(PRODUCTION.stream().noneMatch(c -> c.getSimpleName().endsWith("Test") || c.getSimpleName().equals("TestPlanner")));
        assertTrue(PRODUCTION.stream().filter(c -> c.getPackageName().equals("cn.edu.wut.commute"))
                .allMatch(c -> c.getSimpleName().equals("CommuteBrainApplication")), "Unexpected unassigned production class");
    }

    @Test
    void queryHasNoFrameworkOrImplementationDependencies() {
        noClasses().that().resideInAPackage(ROOT + "query..")
                .should().dependOnClassesThat().resideInAnyPackage("org.springframework..", "tools.jackson..", "com.fasterxml.jackson..",
                        ROOT + "web..", ROOT + "config..", ROOT + "catalog..", ROOT + "planner..", "java.io..", "java.nio.file..")
                .check(PRODUCTION);
    }

    @Test
    void webCannotBypassQueryToReachPlannerExecution() {
        noClasses().that().resideInAPackage(ROOT + "web..")
                .should().dependOnClassesThat().resideInAPackage(ROOT + "planner..")
                .check(PRODUCTION);
    }

    @Test
    void protocolAdapterUsesConsumerContractsRatherThanConcreteExecutionOrHttp() {
        noClasses().that().resideInAPackage(ROOT + "planner")
                .should().dependOnClassesThat().resideInAnyPackage(ROOT + "planner.execution..", ROOT + "web..",
                        ROOT + "config..", "org.springframework.web..", "jakarta.servlet..")
                .check(PRODUCTION);
    }

    @Test
    void catalogDoesNotDependOnWeb() {
        noClasses().that().resideInAPackage(ROOT + "catalog..")
                .should().dependOnClassesThat().resideInAPackage(ROOT + "web..").check(PRODUCTION);
    }

    @Test
    void executionDependsOnlyOnItsConsumerContractsAndNotHttpOrConcreteAdapters() {
        var forbidden = new DescribedPredicate<JavaClass>("HTTP, MVC, or concrete planner adapter (only consumer execution contracts allowed)") {
            public boolean test(JavaClass target) {
                String name = target.getName();
                boolean plannerImplementation = name.startsWith(ROOT + "planner.")
                        && !name.startsWith(ROOT + "planner.execution.")
                        && !name.equals(ROOT + "planner.ExecutionChecks")
                        && !name.equals(ROOT + "planner.PlannerTransport")
                        && !name.startsWith(ROOT + "planner.PlannerTransport$");
                return plannerImplementation || name.startsWith(ROOT + "web.") || name.startsWith("org.springframework.web.")
                        || name.startsWith("jakarta.servlet.") || name.startsWith("java.net.http.");
            }
        };
        noClasses().that().resideInAPackage(ROOT + "planner.execution..")
                .should().dependOnClassesThat(forbidden).check(PRODUCTION);
    }

    @Test
    void businessModulesHaveNoCyclesIncludingTheExecutionSubmodule() {
        slices().assignedFrom(new SliceAssignment() {
            public SliceIdentifier getIdentifierOf(JavaClass type) {
                String pkg = type.getPackageName();
                if (pkg.startsWith(ROOT + "planner.execution")) return SliceIdentifier.of("execution");
                if (pkg.startsWith(ROOT)) return SliceIdentifier.of(pkg.substring(ROOT.length()).split("\\.")[0]);
                return SliceIdentifier.ignore(); // Application bootstrap is outside the business modules.
            }
            public String getDescription() { return "business modules (execution separate from planner contracts)"; }
        }).should().beFreeOfCycles().check(PRODUCTION);
    }
}
