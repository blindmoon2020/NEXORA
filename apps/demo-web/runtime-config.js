/* Deployment-owned public configuration. Never place secrets or tokens here. */
window.NEXORA_RUNTIME_CONFIG = Object.freeze({
  apiBaseUrl: "",
  tenantId: "",
  oidcIssuer: "",
  oidcClientId: "",
  oidcScope: "openid profile",
  redirectUri: window.location.origin + window.location.pathname
});
