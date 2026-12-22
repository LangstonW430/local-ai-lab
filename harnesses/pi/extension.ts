// The only extension Pi loads. Its built-in tools are switched off; every tool here is a
// thin call back into the lab, which runs it through the lab's permission check.
export default async function (pi: any) {
  const base = process.env.LAB_BRIDGE_URL!;
  const token = process.env.LAB_BRIDGE_TOKEN!;

  async function bridge(path: string, body: unknown): Promise<any> {
    const response = await fetch(base + path, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(`lab bridge: HTTP ${response.status}`);
    return response.json();
  }

  for (const tool of await bridge("/lab/tools", {})) {
    pi.registerTool({
      name: tool.name,
      label: tool.name,
      description: tool.description,
      promptSnippet: tool.description.split(". ")[0], // lists it in Pi's system prompt
      parameters: tool.parameters,
      executionMode: "sequential",
      async execute(id: string, params: unknown) {
        const result = await bridge("/lab/call", { id, name: tool.name, arguments: params });
        if (!result.ok) throw new Error(result.output);
        return { content: [{ type: "text", text: result.output }], details: {} };
      },
    });
  }
}
