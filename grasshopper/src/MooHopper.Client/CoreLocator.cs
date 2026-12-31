namespace MooHopper.Client;

/// <summary>Finds the Python interpreter that runs the MooHopper core.</summary>
public static class CoreLocator
{
    public const string EnvironmentVariable = "MOOHOPPER_PYTHON";
    public const string PathFileName = "moohopper-python.txt";

    /// <summary>
    /// Looks, in order, at: the MOOHOPPER_PYTHON environment variable; a moohopper-python.txt
    /// file in <paramref name="installDirectory"/> holding the interpreter path (written by
    /// development builds); a Python environment bundled in a "python" folder there
    /// (what the installer will ship).
    /// </summary>
    public static string FindPython(string installDirectory)
    {
        var fromEnvironment = Environment.GetEnvironmentVariable(EnvironmentVariable);
        if (!string.IsNullOrWhiteSpace(fromEnvironment))
        {
            return Existing(fromEnvironment.Trim(), $"the {EnvironmentVariable} environment variable");
        }

        var pathFile = Path.Combine(installDirectory, PathFileName);
        if (File.Exists(pathFile))
        {
            return Existing(File.ReadAllText(pathFile).Trim(), pathFile);
        }

        var bundled = OperatingSystem.IsWindows()
            ? Path.Combine(installDirectory, "python", "python.exe")
            : Path.Combine(installDirectory, "python", "bin", "python3");
        if (File.Exists(bundled)) return bundled;

        throw new CoreException(
            $"The Python environment for MooHopper was not found. Looked for {bundled}, " +
            $"for {pathFile}, and at the {EnvironmentVariable} environment variable.");
    }

    private static string Existing(string path, string source)
    {
        if (File.Exists(path)) return path;
        throw new CoreException($"The Python interpreter '{path}' named by {source} does not exist.");
    }
}
