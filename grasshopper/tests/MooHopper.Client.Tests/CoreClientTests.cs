using MooHopper.Client;
using Xunit;

namespace MooHopper.Client.Tests;

/// <summary>
/// These tests run against the real core, using the virtual environment in core/.venv
/// (or the interpreter named by MOOHOPPER_PYTHON).
/// </summary>
public class CoreClientTests
{
    private static readonly ProblemDefinition Problem = new(
        Variables: [new Variable("x", 0, 1), new Variable("y", 0, 1)],
        Objectives: [new Objective("cost"), new Objective("gain", Maximize: true)],
        Constraints: ["limit"]);

    private static string Python()
    {
        var fromEnvironment = Environment.GetEnvironmentVariable(CoreLocator.EnvironmentVariable);
        if (!string.IsNullOrWhiteSpace(fromEnvironment)) return fromEnvironment;

        for (var directory = new DirectoryInfo(AppContext.BaseDirectory); directory is not null; directory = directory.Parent)
        {
            var venv = Path.Combine(directory.FullName, "core", ".venv");
            var python = OperatingSystem.IsWindows()
                ? Path.Combine(venv, "Scripts", "python.exe")
                : Path.Combine(venv, "bin", "python");
            if (File.Exists(python)) return python;
        }
        throw new InvalidOperationException(
            "No Python environment for the core. Create core/.venv (see core/README.md) or set MOOHOPPER_PYTHON.");
    }

    private static Evaluation Evaluate(Candidate candidate)
    {
        var x = candidate.Variables["x"];
        var y = candidate.Variables["y"];
        return new Evaluation(
            candidate.Id,
            new Dictionary<string, double> { ["cost"] = x + y, ["gain"] = x },
            new Dictionary<string, double> { ["limit"] = 0.2 - x });
    }

    [Fact]
    public void RunsAnOptimizationToTheEnd()
    {
        using var client = new CoreClient(Python());
        var used = client.Start(Problem, new RunSettings(PopulationSize: 12, Generations: 30, Seed: 1));
        Assert.Equal(new RunSettings("nsga2", 12, 30, 1), used);

        var progress = new Progress(0, 0, 0, false);
        while (!progress.Done)
        {
            var candidates = client.Ask();
            Assert.Equal(12, candidates.Count);
            progress = client.Tell(candidates.Select(Evaluate));
        }

        Assert.Equal(30, progress.Generation);
        Assert.Equal(360, progress.Evaluations);
        Assert.Equal(0, progress.Failures);
        var front = client.ParetoFront();
        Assert.NotEmpty(front);
        Assert.All(front, solution =>
        {
            Assert.True(solution.Feasible);
            Assert.True(solution.Variables["x"] >= 0.2);
            Assert.True(solution.Variables["y"] < 0.1);
            Assert.Equal(solution.Variables["x"], solution.Objectives["gain"], precision: 9);
            Assert.True(solution.Constraints["limit"] <= 0);
        });
    }

    [Fact]
    public void FailedEvaluationsAreAvoidedAndTheSearchGoesOn()
    {
        using var client = new CoreClient(Python());
        client.Start(Problem, new RunSettings(PopulationSize: 12, Generations: 30, Seed: 1));

        // Every design with x above 0.6 cannot be evaluated.
        var progress = new Progress(0, 0, 0, false);
        while (!progress.Done)
        {
            progress = client.Tell(client.Ask().Select(candidate =>
                candidate.Variables["x"] > 0.6 ? Evaluation.Failure(candidate.Id) : Evaluate(candidate)));
        }

        Assert.InRange(progress.Failures, 1, progress.Evaluations - 1);
        var front = client.ParetoFront();
        Assert.True(front.Count > 3);
        Assert.All(front, solution => Assert.InRange(solution.Variables["x"], 0.2, 0.6));
    }

    [Fact]
    public void IntegerVariablesOnlyTakeWholeValuesAndASmallSpaceEndsEarly()
    {
        var problem = new ProblemDefinition(
            Variables: [new Variable("a", 0, 2, Integer: true), new Variable("b", 0, 1, Integer: true)],
            Objectives: [new Objective("f"), new Objective("g")],
            Constraints: []);
        using var client = new CoreClient(Python());
        client.Start(problem, new RunSettings(PopulationSize: 10, Generations: 50, Seed: 1));

        var tried = new List<(double, double)>();
        var progress = new Progress(0, 0, 0, false);
        while (!progress.Done)
        {
            var candidates = client.Ask();
            tried.AddRange(candidates.Select(c => (c.Variables["a"], c.Variables["b"])));
            progress = client.Tell(candidates.Select(c => new Evaluation(
                c.Id,
                new Dictionary<string, double> { ["f"] = c.Variables["a"], ["g"] = c.Variables["b"] - c.Variables["a"] },
                new Dictionary<string, double>())));
        }

        // Only six designs exist; each is tried exactly once and then the run stops.
        Assert.Equal(6, tried.Count);
        Assert.Equal(6, tried.Distinct().Count());
        Assert.All(tried, design => Assert.True(design.Item1 is 0 or 1 or 2 && design.Item2 is 0 or 1));
        Assert.True(progress.Exhausted);
        Assert.True(progress.Generation < 50);
    }

    [Fact]
    public void SteppedVariablesStayOnTheirGrid()
    {
        var problem = new ProblemDefinition(
            Variables: [new Variable("even", 2, 8, Integer: true, Step: 2), new Variable("coarse", 0, 1, Step: 0.1)],
            Objectives: [new Objective("f"), new Objective("g")],
            Constraints: []);
        using var client = new CoreClient(Python());
        client.Start(problem, new RunSettings(PopulationSize: 12, Generations: 1, Seed: 1));

        var grid = Enumerable.Range(0, 11).Select(k => Math.Round(0.1 * k, 12)).ToList();
        Assert.All(client.Ask(), candidate =>
        {
            Assert.Contains(candidate.Variables["even"], new[] { 2.0, 4.0, 6.0, 8.0 });
            Assert.Contains(candidate.Variables["coarse"], grid);  // exactly 0.3, not 0.30000000000000004
        });
    }

    [Fact]
    public void WritesTheHistoryFileAndNeverAsksForADesignTwice()
    {
        var problem = new ProblemDefinition(
            Variables: [new Variable("a", 0, 5, Integer: true), new Variable("b", 0, 5, Integer: true)],
            Objectives: [new Objective("f"), new Objective("g", Maximize: true)],
            Constraints: []);
        var file = Path.Combine(Directory.CreateTempSubdirectory("moohopper-test").FullName, "history.jsonl");
        try
        {
            var asked = new List<(double, double)>();
            var progress = new Progress(0, 0, 0, false);
            using (var client = new CoreClient(Python()))
            {
                client.Start(problem, new RunSettings(PopulationSize: 8, Generations: 30, Seed: 1), historyFile: file);
                while (!progress.Done)
                {
                    var candidates = client.Ask();
                    Assert.NotEmpty(candidates);
                    asked.AddRange(candidates.Select(c => (c.Variables["a"], c.Variables["b"])));
                    progress = client.Tell(candidates.Select(c => new Evaluation(
                        c.Id,
                        new Dictionary<string, double> { ["f"] = c.Variables["a"] + c.Variables["b"], ["g"] = c.Variables["a"] },
                        new Dictionary<string, double>())));
                }
            }

            Assert.Equal(asked.Count, asked.Distinct().Count());
            Assert.Equal(asked.Count, progress.Evaluations);
            Assert.True(progress.Reused > 0);

            var lines = File.ReadAllLines(file);
            Assert.Equal(1 + asked.Count, lines.Length);
            Assert.Contains("\"type\": \"start\"", lines[0]);
            Assert.All(lines.Skip(1), line => Assert.Contains("\"type\": \"evaluation\"", line));
        }
        finally
        {
            Directory.Delete(Path.GetDirectoryName(file)!, recursive: true);
        }
    }

    [Fact]
    public void ReportsErrorsFromTheCoreAndKeepsWorking()
    {
        using var client = new CoreClient(Python());

        var notStarted = Assert.Throws<CoreException>(() => client.Ask());
        Assert.Contains("start", notStarted.Message);

        var badProblem = Problem with { Variables = [new Variable("x", 1, 1)] };
        var invalid = Assert.Throws<CoreException>(() => client.Start(badProblem, new RunSettings()));
        Assert.Contains("lower", invalid.Message);

        client.Start(Problem, new RunSettings(PopulationSize: 4, Generations: 1));
        var candidates = client.Ask();
        var incomplete = Assert.Throws<CoreException>(() => client.Tell(candidates.Skip(1).Select(Evaluate)));
        Assert.Contains("missing results", incomplete.Message);
        Assert.True(client.Tell(candidates.Select(Evaluate)).Done);
    }

    [Fact]
    public void IgnoresPythonSettingsInheritedFromTheHost()
    {
        // Rhino exports PYTHONHOME for its own embedded Python, Anaconda sets PYTHONPATH and
        // CONDA_*; the core must not pick any of it up.
        var python = Python();
        string[] names = ["PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "CONDA_PREFIX", "VIRTUAL_ENV"];
        var before = names.Select(Environment.GetEnvironmentVariable).ToList();
        foreach (var name in names) Environment.SetEnvironmentVariable(name, "/some/other/python");
        try
        {
            using var client = new CoreClient(python);
            client.Start(Problem, new RunSettings(PopulationSize: 4, Generations: 1));
            Assert.Equal(4, client.Ask().Count);
        }
        finally
        {
            for (var i = 0; i < names.Length; i++) Environment.SetEnvironmentVariable(names[i], before[i]);
        }
    }

    [Fact]
    public void FailsClearlyWhenThePythonCannotRunTheCore()
    {
        var missing = Assert.Throws<CoreException>(() => new CoreClient("/no/such/python"));
        Assert.Contains("/no/such/python", missing.Message);

        // An interpreter that starts but exits at once, as one without moohopper installed would.
        var shell = OperatingSystem.IsWindows() ? null : "/usr/bin/false";
        if (shell is null) return;
        using var client = new CoreClient(shell);
        var stopped = Assert.Throws<CoreException>(() => client.Ask());
        Assert.Contains("stopped unexpectedly", stopped.Message);
    }

    [Fact]
    public void LocatorPrefersThePathFileAndExplainsWhenNothingIsFound()
    {
        if (Environment.GetEnvironmentVariable(CoreLocator.EnvironmentVariable) is not null) return;

        var directory = Directory.CreateTempSubdirectory("moohopper-test").FullName;
        try
        {
            var nothing = Assert.Throws<CoreException>(() => CoreLocator.FindPython(directory));
            Assert.Contains(CoreLocator.PathFileName, nothing.Message);

            var python = Python();
            File.WriteAllText(Path.Combine(directory, CoreLocator.PathFileName), python + "\n");
            Assert.Equal(python, CoreLocator.FindPython(directory));

            File.WriteAllText(Path.Combine(directory, CoreLocator.PathFileName), "/no/such/python");
            Assert.Throws<CoreException>(() => CoreLocator.FindPython(directory));
        }
        finally
        {
            Directory.Delete(directory, recursive: true);
        }
    }
}
