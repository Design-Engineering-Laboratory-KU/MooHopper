namespace MooHopper.Client;

/// <summary>
/// A design variable with bounds. An integer variable only takes whole values. With a step,
/// a variable only takes the values Lower, Lower + Step, Lower + 2 * Step, ... up to Upper
/// (an integer variable has a step of 1 unless another is given).
/// </summary>
public sealed record Variable(string Name, double Lower, double Upper, bool Integer = false, double? Step = null);

public sealed record Objective(string Name, bool Maximize = false);

/// <summary>The problem to optimize. A constraint is satisfied when its value is &lt;= 0.</summary>
public sealed record ProblemDefinition(
    IReadOnlyList<Variable> Variables,
    IReadOnlyList<Objective> Objectives,
    IReadOnlyList<string> Constraints);

public sealed record RunSettings(
    string Algorithm = "nsga2",
    int PopulationSize = 40,
    int Generations = 50,
    int? Seed = null);

/// <summary>A point the core wants evaluated.</summary>
public sealed record Candidate(long Id, IReadOnlyDictionary<string, double> Variables);

/// <summary>
/// The evaluated values of a candidate, or, made with <see cref="Failure"/>, the report
/// that it could not be evaluated.
/// </summary>
public sealed record Evaluation(
    long Id,
    IReadOnlyDictionary<string, double> Objectives,
    IReadOnlyDictionary<string, double> Constraints)
{
    private static readonly IReadOnlyDictionary<string, double> None = new Dictionary<string, double>();

    public bool Failed { get; private init; }

    /// <summary>
    /// A candidate that could not be evaluated. The core treats it as worse than every
    /// evaluated candidate and carries on.
    /// </summary>
    public static Evaluation Failure(long id) => new(id, None, None) { Failed = true };
}

/// <param name="Failures">How many of the evaluations so far were failures.</param>
/// <param name="Exhausted">
/// The run ended before the last generation because every design the variables allow
/// has been evaluated. Only happens when integer variables leave few combinations.
/// </param>
/// <param name="Reused">
/// How many proposed designs had been evaluated before and were answered from that earlier
/// result. They are not counted in Evaluations and were not handed out by Ask.
/// </param>
public sealed record Progress(int Generation, int Evaluations, int Failures, bool Done, bool Exhausted = false, int Reused = 0);

/// <summary>A solution on the Pareto front.</summary>
public sealed record Solution(
    IReadOnlyDictionary<string, double> Variables,
    IReadOnlyDictionary<string, double> Objectives,
    IReadOnlyDictionary<string, double> Constraints,
    bool Feasible);

/// <summary>The core could not be started, stopped answering, or rejected a request.</summary>
public sealed class CoreException : Exception
{
    public CoreException(string message) : base(message) { }
    public CoreException(string message, Exception inner) : base(message, inner) { }
}
