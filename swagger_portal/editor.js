const editor = document.getElementById("swagger-editor");
const { EditorContentPersistence, TopBar } = SwaggerEditor.plugins;

function localTopBar() {
  const plugin = TopBar();
  // The default hook fetches public code generator catalogs on every draft load.
  delete plugin.statePlugins.editor.wrapActions.detectContentTypeSuccess;
  return plugin;
}

const sessionPreset = () => SwaggerEditor.presets.monaco()
  .filter((plugin) => plugin !== EditorContentPersistence)
  .map((plugin) => plugin === TopBar ? localTopBar : plugin);

ReactDOM.createRoot(editor).render(React.createElement(SwaggerEditor, {
  url: editor.dataset.specUrl,
  presets: [sessionPreset],
  supportedSubmitMethods: [],
  persistAuthorization: false,
  queryConfigEnabled: false,
}));
