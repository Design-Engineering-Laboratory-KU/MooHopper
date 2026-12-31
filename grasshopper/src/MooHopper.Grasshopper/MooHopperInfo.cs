using Grasshopper.Kernel;

namespace MooHopper.Grasshopper;

public class MooHopperInfo : GH_AssemblyInfo
{
    public override string Name => "MooHopper";
    public override string Description => "Multi-objective optimization for Grasshopper.";
    public override Guid Id => new("3427C98E-DA36-4C47-91AD-449B3C593355");
    public override string AuthorName => "Design Engineering Laboratory KU";
    public override string AuthorContact => "https://github.com/Design-Engineering-Laboratory-KU/MooHopper";
    public override string AssemblyVersion => GetType().Assembly.GetName().Version?.ToString(3) ?? "";
}
