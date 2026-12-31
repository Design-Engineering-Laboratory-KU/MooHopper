using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace MooHopper.Client;

/// <summary>
/// Talks to the MooHopper core: starts <c>python -m moohopper serve</c> and exchanges
/// one JSON request and one JSON response per line over its standard input and output.
/// Not thread safe; use from one thread at a time.
/// </summary>
public sealed class CoreClient : IDisposable
{
    private static readonly UTF8Encoding Utf8 = new(encoderShouldEmitUTF8Identifier: false);

    private readonly Process _process;
    private readonly StringBuilder _stderr = new();
    private bool _disposed;

    /// <param name="pythonPath">The Python interpreter that has the moohopper package installed.</param>
    public CoreClient(string pythonPath)
    {
        var startInfo = new ProcessStartInfo(pythonPath)
        {
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = Utf8,
            StandardOutputEncoding = Utf8,
            StandardErrorEncoding = Utf8,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        startInfo.ArgumentList.Add("-m");
        startInfo.ArgumentList.Add("moohopper");
        startInfo.ArgumentList.Add("serve");
        Isolate(startInfo.Environment);

        try
        {
            _process = Process.Start(startInfo)
                ?? throw new CoreException($"Could not start the MooHopper core with '{pythonPath}'.");
        }
        catch (Exception error) when (error is not CoreException)
        {
            throw new CoreException($"Could not start the MooHopper core with '{pythonPath}': {error.Message}", error);
        }

        _process.ErrorDataReceived += (_, e) =>
        {
            if (e.Data is null) return;
            lock (_stderr) _stderr.AppendLine(e.Data);
        };
        _process.BeginErrorReadLine();
    }

    /// <summary>
    /// Keeps other Pythons on the machine out of ours. The host or the user may have set
    /// variables for a different interpreter: Rhino exports PYTHONHOME for its embedded
    /// Python, Anaconda sets CONDA_* and often PYTHONPATH. Inherited, they make our
    /// interpreter load another installation's standard library or packages and crash.
    /// </summary>
    internal static void Isolate(IDictionary<string, string?> environment)
    {
        foreach (var name in environment.Keys.ToList())
        {
            var upper = name.ToUpperInvariant();
            if (upper.StartsWith("PYTHON") || upper.StartsWith("CONDA")
                || upper is "VIRTUAL_ENV" or "__PYVENV_LAUNCHER__")
            {
                environment.Remove(name);
            }
        }
        environment["PYTHONNOUSERSITE"] = "1";  // nor the packages in the user's own site folder
        environment["PYTHONIOENCODING"] = "utf-8";
    }

    /// <summary>Begin an optimization. Returns the settings the core will use.</summary>
    /// <param name="historyFile">
    /// If given, the core records every evaluation in this file as it happens (JSON Lines).
    /// An existing file is overwritten.
    /// </param>
    public RunSettings Start(ProblemDefinition problem, RunSettings settings, string? historyFile = null)
    {
        var request = new JsonObject
        {
            ["op"] = "start",
            ["problem"] = new JsonObject
            {
                ["variables"] = new JsonArray(problem.Variables.Select(v => (JsonNode)new JsonObject
                {
                    ["name"] = v.Name,
                    ["lower"] = v.Lower,
                    ["upper"] = v.Upper,
                    ["type"] = v.Integer ? "integer" : "real",
                    ["step"] = v.Step,
                }).ToArray()),
                ["objectives"] = new JsonArray(problem.Objectives.Select(o => (JsonNode)new JsonObject
                {
                    ["name"] = o.Name,
                    ["direction"] = o.Maximize ? "maximize" : "minimize",
                }).ToArray()),
                ["constraints"] = new JsonArray(problem.Constraints.Select(c => (JsonNode)new JsonObject
                {
                    ["name"] = c,
                }).ToArray()),
            },
            ["settings"] = new JsonObject
            {
                ["algorithm"] = settings.Algorithm,
                ["population_size"] = settings.PopulationSize,
                ["generations"] = settings.Generations,
                ["seed"] = settings.Seed,
            },
            ["history_file"] = historyFile,
        };
        var used = Send(request)["settings"]!;
        return new RunSettings(
            used["algorithm"]!.GetValue<string>(),
            used["population_size"]!.GetValue<int>(),
            used["generations"]!.GetValue<int>(),
            used["seed"]?.GetValue<int>());
    }

    /// <summary>The next candidates to evaluate. Each must be reported with <see cref="Tell"/>.</summary>
    public IReadOnlyList<Candidate> Ask()
    {
        var response = Send(new JsonObject { ["op"] = "ask" });
        return response["candidates"]!.AsArray()
            .Select(c => new Candidate(c!["id"]!.GetValue<long>(), Numbers(c["variables"])))
            .ToList();
    }

    /// <summary>Report the results for every candidate from the last <see cref="Ask"/>.</summary>
    public Progress Tell(IEnumerable<Evaluation> evaluations)
    {
        var request = new JsonObject
        {
            ["op"] = "tell",
            ["results"] = new JsonArray(evaluations.Select(e => (JsonNode)(e.Failed
                ? new JsonObject { ["id"] = e.Id, ["failed"] = true }
                : new JsonObject
                {
                    ["id"] = e.Id,
                    ["objectives"] = ToJson(e.Objectives),
                    ["constraints"] = ToJson(e.Constraints),
                })).ToArray()),
        };
        var response = Send(request);
        return new Progress(
            response["generation"]!.GetValue<int>(),
            response["evaluations"]!.GetValue<int>(),
            response["failures"]!.GetValue<int>(),
            response["done"]!.GetValue<bool>(),
            response["exhausted"]!.GetValue<bool>(),
            response["reused"]!.GetValue<int>());
    }

    /// <summary>The non-dominated solutions found so far.</summary>
    public IReadOnlyList<Solution> ParetoFront()
    {
        var response = Send(new JsonObject { ["op"] = "result" });
        return response["pareto_front"]!.AsArray()
            .Select(s => new Solution(
                Numbers(s!["variables"]),
                Numbers(s["objectives"]),
                Numbers(s["constraints"]),
                s["feasible"]?.GetValue<bool>() ?? true))
            .ToList();
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        try
        {
            if (!_process.HasExited)
            {
                _process.StandardInput.WriteLine("{\"op\": \"stop\"}");
                _process.StandardInput.Close();
                if (!_process.WaitForExit(2000)) _process.Kill(entireProcessTree: true);
            }
        }
        catch (Exception error) when (error is IOException or InvalidOperationException)
        {
            // The process is already gone.
        }
        _process.Dispose();
    }

    private JsonObject Send(JsonObject request)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        string? line;
        try
        {
            _process.StandardInput.WriteLine(request.ToJsonString());
            _process.StandardInput.Flush();
            line = _process.StandardOutput.ReadLine();
        }
        catch (IOException error)
        {
            throw new CoreException(StoppedMessage(), error);
        }
        if (line is null) throw new CoreException(StoppedMessage());

        JsonObject response;
        try
        {
            response = JsonNode.Parse(line)!.AsObject();
        }
        catch (Exception error) when (error is JsonException or InvalidOperationException or NullReferenceException)
        {
            throw new CoreException($"The MooHopper core sent an unreadable response: {line}", error);
        }
        if (response["ok"]?.GetValue<bool>() != true)
        {
            throw new CoreException(response["error"]?.GetValue<string>() ?? "The MooHopper core reported an unknown error.");
        }
        return response;
    }

    private string StoppedMessage()
    {
        _process.WaitForExit(1000);
        string detail;
        lock (_stderr) detail = _stderr.ToString().Trim();
        return detail.Length == 0
            ? "The MooHopper core stopped unexpectedly."
            : $"The MooHopper core stopped unexpectedly: {detail}";
    }

    private static JsonObject ToJson(IReadOnlyDictionary<string, double> values)
    {
        var json = new JsonObject();
        foreach (var (name, value) in values) json[name] = value;
        return json;
    }

    private static IReadOnlyDictionary<string, double> Numbers(JsonNode? node)
    {
        var values = new Dictionary<string, double>();
        if (node is JsonObject json)
        {
            foreach (var (name, value) in json) values[name] = value!.GetValue<double>();
        }
        return values;
    }
}
