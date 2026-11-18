// Usage: dotnet run --project tools/ooxml-validate -- deck1.pptx [deck2.pptx ...]
// Exit code 1 if any file has validation errors (the usual cause of PowerPoint's "repair" prompt).
using DocumentFormat.OpenXml;
using DocumentFormat.OpenXml.Packaging;
using DocumentFormat.OpenXml.Validation;

var failed = 0;
foreach (var path in args)
{
    using var doc = PresentationDocument.Open(path, false);
    var errors = new OpenXmlValidator(FileFormatVersions.Microsoft365).Validate(doc).ToList();
    Console.WriteLine($"{path}: {errors.Count} error(s)");
    foreach (var e in errors.Take(25))
        Console.WriteLine($"  {e.Part?.Uri} {e.Path?.XPath}: {e.Description}");
    if (errors.Count > 0) failed++;
}
return failed == 0 ? 0 : 1;
