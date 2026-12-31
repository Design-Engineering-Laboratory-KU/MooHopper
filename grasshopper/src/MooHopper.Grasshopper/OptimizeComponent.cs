using Grasshopper;
using Grasshopper.GUI.Base;
using Grasshopper.Kernel;
using Grasshopper.Kernel.Data;
using Grasshopper.Kernel.Special;
using Grasshopper.Kernel.Types;
using MooHopper.Client;
using Rhino;

namespace MooHopper.Grasshopper;

/// <summary>
/// Drives the number sliders wired into "Variables" to minimize the values wired into
/// "Objectives". The search itself runs in the MooHopper core (a separate process); this
/// component only moves the sliders, recomputes the document and reports what came out.
/// </summary>
public class OptimizeComponent : GH_Component
{
    private const int VariablesInput = 0;
    private const int ObjectivesInput = 1;
    private const int ConstraintsInput = 2;
    private const int PopulationInput = 3;
    private const int GenerationsInput = 4;
    private const int RunInput = 5;
    private const int FileInput = 6;
    private const int SeedInput = 7;
    private const int AlgorithmInput = 8;
    private const int SelectInput = 9;

    private volatile bool _running;
    private volatile bool _cancel;
    private bool? _lastRun;
    private volatile string _status = "Idle. Set Run to true to start.";
    private volatile string? _error;
    private volatile string? _warning;
    private volatile IReadOnlyList<Solution> _front = Array.Empty<Solution>();
    private IReadOnlyList<string> _variableNames = Array.Empty<string>();
    private IReadOnlyList<string> _objectiveNames = Array.Empty<string>();
    // The result and index last put on the sliders through Select, so it is done once.
    private IReadOnlyList<Solution>? _appliedFront;
    private int _appliedIndex = -1;

    public OptimizeComponent()
        : base(
            "MooHopper", "Moo",
            "Multi-objective optimization. Wire number sliders into Variables and the values to minimize into Objectives.",
            "MooHopper", "Optimize")
    {
    }

    public override Guid ComponentGuid => new("701F45C3-63FE-4212-9D16-520D10B7E94D");

    protected override void RegisterInputParams(GH_InputParamManager pManager)
    {
        pManager.AddNumberParameter("Variables", "V", "Number sliders to vary. Connect sliders directly. Only values a slider can hold are tried: whole numbers for an integer slider, its decimal places for a floating point one.", GH_ParamAccess.list);
        pManager.AddNumberParameter("Objectives", "O", "Values to minimize. To maximize a value, negate it.", GH_ParamAccess.list);
        pManager.AddNumberParameter("Constraints", "C", "Optional. Each value must be 0 or less for a design to be feasible.", GH_ParamAccess.list);
        pManager.AddIntegerParameter("Population", "P", "Designs evaluated per generation.", GH_ParamAccess.item, 20);
        pManager.AddIntegerParameter("Generations", "G", "Number of generations to run.", GH_ParamAccess.item, 10);
        pManager.AddBooleanParameter("Run", "R", "Set to true to start. Set back to false to cancel a run.", GH_ParamAccess.item, false);
        pManager.AddTextParameter("File", "F", "Optional. A file in which every evaluated design is recorded as the run goes (JSON Lines). An existing file is overwritten. A relative path is taken from the folder of this Grasshopper file.", GH_ParamAccess.item);
        pManager.AddIntegerParameter("Seed", "S", "Optional. A whole number that fixes the random choices: the same seed on the same definition gives the same result.", GH_ParamAccess.item);
        pManager.AddTextParameter("Algorithm", "A", "nsga2 (the default; best for 2 or 3 objectives) or nsga3 (for 3 or more objectives).", GH_ParamAccess.item, "nsga2");
        pManager.AddIntegerParameter("Select", "i", "Optional. The index of a design in the outputs (its branch number). The sliders are set to that design, so the model shows it.", GH_ParamAccess.item);
        pManager[ConstraintsInput].Optional = true;
        pManager[FileInput].Optional = true;
        pManager[SeedInput].Optional = true;
        pManager[SelectInput].Optional = true;
    }

    protected override void RegisterOutputParams(GH_OutputParamManager pManager)
    {
        pManager.AddTextParameter("Status", "S", "What the optimization is doing.", GH_ParamAccess.item);
        pManager.AddNumberParameter("Variables", "V", "Slider values of the Pareto-optimal designs, one branch per design.", GH_ParamAccess.tree);
        pManager.AddNumberParameter("Objectives", "O", "Objective values of the Pareto-optimal designs, one branch per design.", GH_ParamAccess.tree);
    }

    protected override void SolveInstance(IGH_DataAccess DA)
    {
        var run = false;
        DA.GetData(RunInput, ref run);

        // While a run is in progress this component is recomputed once per evaluated design,
        // because it sits downstream of the sliders. Those passes must not start another run.
        if (_running)
        {
            if (!run) _cancel = true;
        }
        else if (run && _lastRun == false)
        {
            // Only a change from false to true starts a run, so opening a file whose
            // Run input is already true does not set one off.
            TryStart(DA);
        }
        _lastRun = run;

        var select = -1;
        if (!_running && DA.GetData(SelectInput, ref select)) ApplySelected(select);

        if (_error is { } error) AddRuntimeMessage(GH_RuntimeMessageLevel.Error, error);
        if (_warning is { } warning) AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, warning);
        Message = _running ? "Running" : null;
        DA.SetData(0, _status);
        DA.SetDataTree(1, ToTree(_front, s => s.Variables, _variableNames));
        DA.SetDataTree(2, ToTree(_front, s => s.Objectives, _objectiveNames));
    }

    private void TryStart(IGH_DataAccess DA)
    {
        _error = null;
        _warning = null;
        try
        {
            var document = OnPingDocument() ?? throw new InvalidOperationException("The component is not in a document.");

            var sources = Params.Input[VariablesInput].Sources;
            var sliders = sources.OfType<GH_NumberSlider>().ToList();
            if (sliders.Count == 0 || sliders.Count != sources.Count)
            {
                throw new InvalidOperationException("Variables must be connected directly to number sliders, and to nothing else.");
            }

            var objectives = new List<double>();
            if (!DA.GetDataList(ObjectivesInput, objectives) || objectives.Count == 0)
            {
                throw new InvalidOperationException("Connect at least one value to Objectives.");
            }
            var constraints = new List<double>();
            DA.GetDataList(ConstraintsInput, constraints);

            int population = 20, generations = 10;
            DA.GetData(PopulationInput, ref population);
            DA.GetData(GenerationsInput, ref generations);

            var problem = new ProblemDefinition(
                sliders.Select(ToVariable).ToList(),
                objectives.Select((_, i) => new Objective($"f{i}")).ToList(),
                constraints.Select((_, i) => $"g{i}").ToList());
            var algorithm = "nsga2";
            DA.GetData(AlgorithmInput, ref algorithm);
            int? seed = null;
            var seedValue = 0;
            if (DA.GetData(SeedInput, ref seedValue)) seed = seedValue;
            var settings = new RunSettings(
                (algorithm ?? "nsga2").Trim().ToLowerInvariant(), population, generations, seed);
            var historyFile = HistoryFile(DA, document);
            var python = CoreLocator.FindPython(Path.GetDirectoryName(GetType().Assembly.Location) ?? "");

            _variableNames = problem.Variables.Select(v => v.Name).ToList();
            _objectiveNames = problem.Objectives.Select(o => o.Name).ToList();
            _front = Array.Empty<Solution>();
            _status = "Starting.";
            _cancel = false;
            _running = true;
            // The loop waits for the UI thread, so it only begins once this solution has finished.
            Task.Run(() => Optimize(document, sliders, problem, settings, python, historyFile));
        }
        catch (Exception error) when (error is InvalidOperationException or CoreException)
        {
            _error = error.Message;
            _status = "Could not start.";
        }
    }

    /// <summary>Runs on a background thread; every touch of the document goes through the UI thread.</summary>
    private void Optimize(GH_Document document, List<GH_NumberSlider> sliders, ProblemDefinition problem, RunSettings settings, string python, string? historyFile)
    {
        var original = sliders.Select(s => s.CurrentValue).ToList();
        try
        {
            using var client = new CoreClient(python);
            client.Start(problem, settings, historyFile);

            var progress = new Progress(0, 0, 0, false);
            while (!progress.Done && !_cancel)
            {
                var evaluations = new List<Evaluation>();
                foreach (var candidate in client.Ask())
                {
                    if (_cancel) break;
                    Evaluation? evaluation = null;
                    Exception? failure = null;
                    RhinoApp.InvokeAndWait(() =>
                    {
                        try { evaluation = Evaluate(document, sliders, problem, candidate); }
                        catch (Exception error) { failure = error; }
                    });
                    if (failure is not null) throw failure;
                    evaluations.Add(evaluation!);
                }
                if (_cancel) break;

                progress = client.Tell(evaluations);
                _front = client.ParetoFront();
                _status = $"Generation {progress.Generation} of {settings.Generations}, {Evaluated(progress)}.";
            }

            _status = _cancel
                ? $"Cancelled after {progress.Generation} of {settings.Generations} generations, {Evaluated(progress)}."
                : progress.Exhausted
                    ? $"Finished early, every possible design was tried: {Evaluated(progress)}, {_front.Count} on the Pareto front."
                    : $"Finished: {Evaluated(progress)}, {_front.Count} on the Pareto front.";
            if (progress.Evaluations > 0 && progress.Failures == progress.Evaluations)
            {
                _warning = "No design could be evaluated: Objectives or Constraints never produced a complete set of numbers. Check the wiring and the components upstream.";
            }
        }
        catch (Exception error)
        {
            _error = error.Message;
            _status = "Stopped by an error.";
        }
        finally
        {
            _running = false;
            RhinoApp.InvokeOnUiThread(new Action(() =>
            {
                // Put the sliders back where the user left them and show the result.
                for (var i = 0; i < sliders.Count; i++)
                {
                    sliders[i].SetSliderValue(original[i]);
                    sliders[i].ExpireSolution(false);
                }
                ExpireSolution(false);
                document.NewSolution(false);
            }));
        }
    }

    /// <summary>
    /// Sets the sliders to the design at <paramref name="index"/> of the result. Sliders
    /// cannot be moved while the document is being computed, so the change is scheduled
    /// for right after; that recomputes this component, which then finds nothing to do.
    /// </summary>
    private void ApplySelected(int index)
    {
        var front = _front;
        if (index < 0 || front.Count == 0) return;
        if (index >= front.Count)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Warning,
                $"Select is {index}, but the result has {front.Count} designs (0 to {front.Count - 1}).");
            return;
        }
        // Once per result and index: the user can move the sliders afterwards without
        // having them pulled back, and a slider that cannot hold the value does not loop.
        if (ReferenceEquals(front, _appliedFront) && index == _appliedIndex) return;

        var sources = Params.Input[VariablesInput].Sources;
        var sliders = sources.OfType<GH_NumberSlider>().ToList();
        if (sliders.Count != sources.Count || sliders.Count != _variableNames.Count)
        {
            AddRuntimeMessage(GH_RuntimeMessageLevel.Warning,
                "Select was not applied: the sliders connected to Variables are not the ones the result was made with.");
            return;
        }
        var document = OnPingDocument();
        if (document is null) return;

        _appliedFront = front;
        _appliedIndex = index;
        var values = _variableNames.Select(name => (decimal)front[index].Variables[name]).ToList();
        if (sliders.Select((slider, i) => slider.CurrentValue == values[i]).All(same => same)) return;
        document.ScheduleSolution(1, _ =>
        {
            for (var i = 0; i < sliders.Count; i++)
            {
                sliders[i].SetSliderValue(values[i]);
                sliders[i].ExpireSolution(false);
            }
        });
    }

    private string? HistoryFile(IGH_DataAccess DA, GH_Document document)
    {
        string? file = null;
        if (!DA.GetData(FileInput, ref file) || string.IsNullOrWhiteSpace(file)) return null;
        if (Path.IsPathRooted(file)) return file;
        if (!document.IsFilePathDefined)
        {
            throw new InvalidOperationException(
                "File is a relative path, but this Grasshopper file has not been saved yet. Save it first or give a full path.");
        }
        return Path.Combine(Path.GetDirectoryName(document.FilePath)!, file);
    }

    /// <summary>
    /// Describes a slider to the core so that it only proposes values the slider can hold:
    /// whole numbers, even or odd numbers, or numbers with the slider's decimal places.
    /// </summary>
    private static Variable ToVariable(GH_NumberSlider slider, int index)
    {
        var name = $"x{index}";
        var lower = (double)slider.Slider.Minimum;
        var upper = (double)slider.Slider.Maximum;
        switch (slider.Slider.Type)
        {
            case GH_SliderAccuracy.Integer:
                return new Variable(name, lower, upper, Integer: true);
            case GH_SliderAccuracy.Even:
            case GH_SliderAccuracy.Odd:
                // Start from the first even (or odd) number inside the slider's range.
                var remainder = slider.Slider.Type == GH_SliderAccuracy.Even ? 0 : 1;
                var first = Math.Ceiling(lower);
                if (((long)first % 2 + 2) % 2 != remainder) first += 1;
                if (first + 2 > upper)
                {
                    throw new InvalidOperationException(
                        $"Slider '{slider.NickName}' has fewer than two values to choose from. Widen its range.");
                }
                return new Variable(name, first, Math.Floor(upper), Integer: true, Step: 2);
            default:
                return new Variable(name, lower, upper, Step: Math.Pow(10, -slider.Slider.DecimalPlaces));
        }
    }

    private static string Evaluated(Progress progress) =>
        progress.Failures == 0
            ? $"{progress.Evaluations} designs evaluated"
            : $"{progress.Evaluations} designs evaluated ({progress.Failures} failed)";

    /// <summary>Runs on the UI thread: apply one candidate to the sliders, recompute, read the values back.</summary>
    private Evaluation Evaluate(GH_Document document, List<GH_NumberSlider> sliders, ProblemDefinition problem, Candidate candidate)
    {
        for (var i = 0; i < sliders.Count; i++)
        {
            sliders[i].SetSliderValue((decimal)candidate.Variables[problem.Variables[i].Name]);
            sliders[i].ExpireSolution(false);
        }
        document.NewSolution(false);

        // A design whose model breaks (a null, an error upstream, a different number of
        // values) is reported as failed; the core steers away from it and the run goes on.
        var objectives = ReadNumbers(Params.Input[ObjectivesInput], problem.Objectives.Select(o => o.Name).ToList());
        var constraints = ReadNumbers(Params.Input[ConstraintsInput], problem.Constraints);
        return objectives is null || constraints is null
            ? Evaluation.Failure(candidate.Id)
            : new Evaluation(candidate.Id, objectives, constraints);
    }

    /// <summary>The values currently in an input, or null when they are not a complete set of numbers.</summary>
    private static Dictionary<string, double>? ReadNumbers(IGH_Param input, IReadOnlyList<string> names)
    {
        var values = new List<double>();
        foreach (var goo in input.VolatileData.AllData(false))
        {
            if (goo is not GH_Number { IsValid: true } number || !double.IsFinite(number.Value)) return null;
            values.Add(number.Value);
        }
        if (values.Count != names.Count) return null;
        return names.Select((name, i) => (name, value: values[i])).ToDictionary(p => p.name, p => p.value);
    }

    private static DataTree<double> ToTree(
        IReadOnlyList<Solution> front,
        Func<Solution, IReadOnlyDictionary<string, double>> values,
        IReadOnlyList<string> names)
    {
        var tree = new DataTree<double>();
        for (var i = 0; i < front.Count; i++)
        {
            var row = values(front[i]);
            tree.AddRange(names.Select(name => row[name]), new GH_Path(i));
        }
        return tree;
    }
}
