const viewer = document.getElementById("swagger-root");

SwaggerUIBundle({
  domNode: viewer,
  url: viewer.dataset.specUrl,
  presets: [SwaggerUIBundle.presets.apis],
  deepLinking: true,
  validatorUrl: null,
  queryConfigEnabled: false,
  persistAuthorization: false,
  supportedSubmitMethods: viewer.dataset.interactive === "true"
    ? ["get", "post", "patch", "delete"]
    : [],
});
