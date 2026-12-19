using System.Text.Json;

internal record WorkItem(string Id, int Order, string[] Dependencies, string[] Criteria);

internal record PlanningInput(List<WorkItem> Tasks, HashSet<string> Pinned)
{
    public static PlanningInput Read(Dictionary<string, JsonElement> records)
    {
        var input = new PlanningInput([], []);
        foreach (var (id, record) in records)
        {
            switch (record.GetProperty("kind").GetString())
            {
                case "Dependency" when record.GetProperty("status").GetString() == "PINNED":
                    input.Pinned.Add(id);
                    break;
                case "Task":
                    int order = record.GetProperty("source").GetProperty("item").GetInt32();
                    input.Tasks.Add(new WorkItem(id, order, Targets(record, "depends_on"), Targets(record, "requires")));
                    break;
            }
        }
        if (input.Tasks.Count == 0) throw new InvalidDataException("Missing tasks");
        return input;
    }

    private static string[] Targets(JsonElement record, string key) =>
        record.GetProperty(key).EnumerateArray().Select(value => value.GetString()!).ToArray();
}
