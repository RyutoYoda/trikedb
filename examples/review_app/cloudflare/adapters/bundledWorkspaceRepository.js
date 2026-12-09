// Infrastructure adapter for the public fictional demo bundled at build time.
export class BundledWorkspaceRepository {
  constructor(assets, requestUrl) {
    this.assets = assets;
    this.requestUrl = requestUrl;
  }

  async find(id) {
    const response = await this.assets.fetch(
      new Request(new URL("/demo-data.json", this.requestUrl)),
    );
    if (!response.ok) throw new Error("Demo data was not built");
    const data = await response.json();
    const workspaceId = id || data.default_workspace;
    const workspace = data.workspaces?.[workspaceId];
    if (!workspace) return null;
    return {
      id: workspaceId,
      ...workspace,
      workspaces: Object.entries(data.workspaces).map(([key, value]) => ({
        id: key,
        label: key.replaceAll("-", " ").replaceAll("_", " ")
          .replace(/\b\w/g, (character) => character.toUpperCase()),
        file: value.file,
      })),
    };
  }

  async version() {
    const response = await this.assets.fetch(
      new Request(new URL("/demo-data.json", this.requestUrl)),
    );
    if (!response.ok) throw new Error("Demo data was not built");
    return (await response.json()).version;
  }
}
