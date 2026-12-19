internal record TaskState(string Id, bool DeclaredDone, string[] BlockedBy, string[] Criteria);
internal record Plan(string? Next, List<TaskState> Tasks);

internal static class Planner
{
    public static Plan Create(PlanningInput input, string[] completed)
    {
        var tasks = input.Tasks.ToDictionary(task => task.Id);
        CheckCycles(tasks);
        var done = new HashSet<string>(completed);
        foreach (var id in done)
            if (!tasks.ContainsKey(id)) throw new InvalidDataException($"Unknown completed task: {id}");

        List<TaskState> states = [];
        foreach (var task in tasks.Values.OrderBy(t => t.Order).ThenBy(t => t.Id, StringComparer.Ordinal))
        {
            var blockers = task.Dependencies.Where(id => !input.Pinned.Contains(id) && !done.Contains(id)).ToArray();
            if (done.Contains(task.Id) && blockers.Length != 0)
                throw new InvalidDataException($"Inconsistent completion: {task.Id} needs {blockers[0]}");
            states.Add(new TaskState(task.Id, done.Contains(task.Id), blockers, task.Criteria));
        }

        string? next = states.FirstOrDefault(t => !t.DeclaredDone && t.BlockedBy.Length == 0)?.Id;
        return new Plan(next, states);
    }

    private static void CheckCycles(Dictionary<string, WorkItem> tasks)
    {
        HashSet<string> visited = [];
        List<string> path = [];
        foreach (var id in tasks.Keys) Visit(id);

        void Visit(string id)
        {
            if (!tasks.TryGetValue(id, out var task) || visited.Contains(id)) return;
            int start = path.IndexOf(id);
            if (start >= 0)
                throw new InvalidDataException("Cycle: " + string.Join(" -> ", path.Skip(start).Append(id)));
            path.Add(id);
            foreach (var target in task.Dependencies) Visit(target);
            path.RemoveAt(path.Count - 1);
            visited.Add(id);
        }
    }
}
