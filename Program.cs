using System.Text;
using System.Text.Json;

Console.OutputEncoding = new UTF8Encoding(false);
try
{
    switch (args)
    {
        case ["reservation", var readWorkspace, var readTask]:
            Write(new ReservationService(new WorkspaceFiles(readWorkspace), readTask, TimeProvider.System).Inspect());
            return 0;

        case ["reserve", var reserveWorkspace, var reserveTask, var owner, var version, var seconds, .. var scope]:
            var writeFiles = scope switch
            {
                [] => null,
                ["--writes", .. var paths] when paths.Length > 0 => paths,
                _ => throw new ArgumentException("Expected --writes PATH [PATH ...]")
            };
            var claim = new ReservationService(new WorkspaceFiles(reserveWorkspace), reserveTask, TimeProvider.System)
                .Reserve(owner, ReservationNumber(version), ReservationNumber(seconds), writeFiles);
            Write(claim);
            return claim.Refusal == null ? 0 : 3;

        case ["complete", var resultWorkspace, var resultTask, var holder, var generation, var proof]:
            var resultClaim = new ReservationService(new WorkspaceFiles(resultWorkspace), resultTask, TimeProvider.System)
                .Complete(holder, ReservationNumber(generation), proof);
            Write(resultClaim);
            return resultClaim.Refusal == null ? 0 : 3;

        case ["snapshot", var baseDir, var scopeFile]:
            Write(Snapshot.Create(new WorkspaceFiles(baseDir), scopeFile));
            return 0;

        case ["preview", var previewRoot, var destination, var proposal, var predecessor]:
            var review = Handoff(previewRoot, destination).Preview(proposal, predecessor);
            Write(review.Payload);
            return review.Code;

        case ["publish", var publishRoot, var store, var candidate, var expectedVersion, .. var digest]
            when digest.Length <= 1:
            var publication = Handoff(publishRoot, store).Publish(candidate, expectedVersion, digest.SingleOrDefault());
            Write(publication.Payload);
            return publication.Code;

        case ["handoff", var readRoot, var archive, .. var versions] when versions.Length <= 1:
            var selected = Handoff(readRoot, archive).Read(versions.SingleOrDefault());
            Write(selected.Payload);
            return selected.Code;

        case ["resume", var workspace, var manifest]:
            var view = Resume.Check(new WorkspaceFiles(workspace), manifest, ProbeSources.Enumerate);
            Write(view);
            return view.Status == "CURRENT" ? 0 : 3;

        case ["suggest", var doc, var graphPath, var taskId, var root, var symbol, var expected,
              var program, .. var entries] when entries.Length <= 1:
            if (!Path.IsPathFullyQualified(program) || entries.Any(e => !Path.IsPathFullyQualified(e)))
                throw new ArgumentException("Supply trusted absolute executable and entry paths");
            using (var json = JsonDocument.Parse(File.ReadAllBytes(graphPath)))
            {
                var document = new SourceDocument(doc);
                var inputGraph = PlanningInput.Read(ReferenceCheck.Validate(document, json.RootElement));
                var task = inputGraph.Tasks.Single(t => t.Id == taskId);
                var cli = new CliProcess(program, entries.SingleOrDefault());
                var reader = new CodeGraphReader(cli, Path.GetFullPath(root));
                var result = await CodeSuggestions.ForTask(task, reader, symbol, expected);
                Write(new { snapshot = document.Snapshot, task = json.RootElement.GetProperty("records")
                    .EnumerateArray().Single(r => r.GetProperty("id").GetString() == taskId), result, reader.Calls });
            }
            return 0;

        case ["import", var file]:
            Import(new SourceDocument(file));
            return 0;

        case ["import-git", var repo, var oid, var name]:
            Import(new SourceDocument(name, GitBlob.Read(repo, oid)));
            return 0;

        case ["context", var spec, var links, .. var limits] when limits.Length <= 1:
            var budget = limits.Length == 0 ? 6000 : int.Parse(limits[0]);
            using (var json = JsonDocument.Parse(File.ReadAllBytes(links)))
            {
                var sourceText = new SourceDocument(spec);
                var graph = ReferenceCheck.Validate(sourceText, json.RootElement);
                Console.Write(SourceContext.Render(sourceText, graph, budget));
            }
            return 0;

        case ["containment", var specification, .. var reports] when reports.Length <= 1:
            var evidence = ContainmentAdapter.Check(new SourceDocument(specification), reports.SingleOrDefault());
            Write(evidence);
            return evidence.ExitCode;

        case ["freshness", var current, var history, var artifact, var binary]:
            var comparison = ContainmentHistory.Compare(new SourceDocument(current), history, artifact, binary);
            Write(comparison);
            return comparison.Status == "CURRENT" ? 0 : 3;

        case ["plan", var input, var annotations, .. var options]:
            var completed = options switch
            {
                [] => Array.Empty<string>(),
                ["--done", .. var ids] when ids.Length > 0 => ids,
                _ => throw new ArgumentException("Expected --done ID [ID ...]")
            };
            using (var json = JsonDocument.Parse(File.ReadAllBytes(annotations)))
            {
                var document = new SourceDocument(input);
                var records = ReferenceCheck.Validate(document, json.RootElement);
                var plan = PlanningInput.Read(records);
                Write(new { snapshot = document.Snapshot, plan = Planner.Create(plan, completed) });
            }
            return 0;

        case ["validate", var source, var fixture]:
            using (var json = JsonDocument.Parse(File.ReadAllBytes(fixture)))
                ReferenceCheck.Validate(new SourceDocument(source), json.RootElement);
            Console.WriteLine("OK SG00/1");
            return 0;

        default:
            Console.Error.WriteLine("Usage: SoftwareGraph import FILE | import-git REPO OID NAME | " +
                                    "validate FILE SG00 | plan FILE SG00 [--done ID ...] | " +
                                    "containment FILE [REPORT] | context FILE SG00 [BYTES] | " +
                                    "suggest FILE SG00 TASK ROOT SYMBOL LAST_INDEXED PROGRAM [ENTRY] | " +
                                    "freshness FILE HISTORY REPORT BINARY | resume ROOT MANIFEST | " +
                                    "reservation ROOT TASK | reserve ROOT TASK OWNER EXPECTED SECONDS [--writes PATH ...] | " +
                                    "complete ROOT TASK OWNER VERSION EVIDENCE | " +
                                    "snapshot ROOT SPEC | preview ROOT STORE MANIFEST EXPECTED | " +
                                    "publish ROOT STORE MANIFEST EXPECTED [SHA256] | handoff ROOT STORE [VERSION]");
            return 2;
    }
}
catch (Exception error) when (error is IOException or UnauthorizedAccessException or InvalidDataException
    or JsonException or DecoderFallbackException or InvalidOperationException or KeyNotFoundException
    or FormatException or ArgumentException or OverflowException)
{
    Console.Error.WriteLine(error.Message);
    return 1;
}

static long ReservationNumber(string text) =>
    long.Parse(text, System.Globalization.NumberStyles.None, System.Globalization.CultureInfo.InvariantCulture);

static void Import(SourceDocument document)
{
    var records = StartImporter.Read(document).ToArray();
    Write(new { schema = "SG01/1", snapshot = document.Snapshot, records });
}

static HandoffService Handoff(string root, string store)
{
    var workspace = new WorkspaceFiles(root);
    return new HandoffService(workspace, workspace.ManifestPath(store), ProbeSources.Enumerate);
}

static void Write<T>(T value) => Console.WriteLine(JsonSerializer.Serialize(value, new JsonSerializerOptions
{
    WriteIndented = true,
    PropertyNamingPolicy = JsonNamingPolicy.CamelCase
}));
