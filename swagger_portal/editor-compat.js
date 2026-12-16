// Swagger Editor's UMD build still reads these globals in the browser.
// https://github.com/swagger-api/swagger-editor/issues/5894
// https://github.com/swagger-api/swagger-editor/issues/5893
const editorDependencies = {
  react: globalThis.React,
  "react-dom": globalThis.ReactDOM,
};

globalThis.require = (name) => {
  if (!Object.hasOwn(editorDependencies, name)) {
    throw new Error(`Unsupported Swagger Editor dependency: ${name}`);
  }
  return editorDependencies[name];
};
globalThis.process = { env: { NODE_ENV: "production" } };
globalThis.PACKAGE_VERSION = "5.11.3";
globalThis.GIT_COMMIT = undefined;
globalThis.GIT_DIRTY = undefined;
globalThis.BUILD_TIME = undefined;
