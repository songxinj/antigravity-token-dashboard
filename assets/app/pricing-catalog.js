/* Antigravity Token Dashboard - Shared Pricing Catalog (Single Source of Truth for Frontend & Backend) */
(function (global) {
  'use strict';

  var CATALOG = /*PRICING_CATALOG_JSON_START*/{
    "version": 1,
    "referenceDate": "2026-12-26",
    "defaultUsdCnyRate": 6.7075,
    "openRouterModelsUrl": "https://openrouter.ai/api/v1/models",
    "fxSources": [
      {
        "name": "ExchangeRate-API",
        "url": "https://open.er-api.com/v6/latest/USD",
        "format": "er_api"
      },
      {
        "name": "Fawaz Currency API",
        "url": "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json",
        "format": "fawaz"
      },
      {
        "name": "Frankfurter (ECB)",
        "url": "https://api.frankfurter.dev/v1/latest?base=USD&symbols=CNY",
        "format": "frankfurter"
      }
    ],
    "defaultSyncFamilies": [
      "Gemini 4 Neon",
      "Gemini 4 Hydrogen",
      "Gemini 4 Argon",
      "Gemini 4 Carbon",
      "Gemini Helium",
      "Gemini 3.8 Flash",
      "Gemini 3.7 Flash",
      "Gemini 3.1 Pro",
      "Gemini Flash Worker",
      "Gemini Browser Subagent",
      "Gemini Flash (Compaction)",
      "Claude Opus 5.5",
      "Claude Sonnet 5.5",
      "Claude Opus 4.6",
      "Claude Sonnet 4.6",
      "GPT-OSS 120B"
    ],
    "defaultPriceRules": [
      { "all": ["claude", "opus", "5\\.5"], "input": 4.00, "cache": 0.20, "output": 20.00, "isFallback": false },
      { "all": ["claude", "sonnet", "5\\.5"], "input": 2.00, "cache": 0.10, "output": 10.00, "isFallback": false },
      { "all": ["claude", "opus"], "input": 5.00, "cache": 0.50, "output": 25.00, "isFallback": false },
      { "all": ["claude", "sonnet"], "input": 3.00, "cache": 0.30, "output": 15.00, "isFallback": false },
      { "all": ["\\bneon\\b"], "input": 3.00, "cache": 0.15, "output": 15.00, "isFallback": false },
      { "all": ["hydrogen"], "input": 1.50, "cache": 0.075, "output": 7.50, "isFallback": false },
      { "all": ["\\bhelium\\b"], "input": 1.50, "cache": 0.075, "output": 7.50, "isFallback": false },
      { "any": ["\\bargon\\b", "\\bcarbon\\b"], "input": 4.00, "cache": 0.20, "output": 20.00, "isFallback": false },
      { "all": ["browser\\s*subagent"], "input": 0.75, "cache": 0.075, "output": 3.75, "isFallback": false },
      { "all": ["context\\s*compaction"], "input": 0.75, "cache": 0.075, "output": 3.75, "isFallback": true },
      { "all": ["gemini", "\\bflash\\b"], "input": 0.75, "cache": 0.075, "output": 3.75, "isFallback": false },
      { "all": ["gemini", "3\\.1", "\\bpro\\b"], "input": 2.00, "cache": 0.20, "output": 12.00, "isFallback": false },
      { "all": ["gpt-?oss", "120b"], "input": 0.15, "cache": 0.075, "output": 0.60, "isFallback": false }
    ],
    "fallbackPrice": { "input": 1.00, "cache": 0.10, "output": 6.00, "isFallback": true },
    "openRouterRules": [
      { "all": ["\\bneon\\b"], "candidates": ["google/gemini-4-neon", "~google/gemini-neon-latest"] },
      { "all": ["hydrogen"], "candidates": ["google/gemini-4-hydrogen"] },
      { "all": ["\\bhelium\\b"], "candidates": ["google/gemini-helium", "google/gemini-4-helium", "~google/gemini-helium-latest"] },
      { "all": ["\\bargon\\b"], "candidates": ["google/gemini-4-argon"] },
      { "all": ["\\bcarbon\\b"], "candidates": ["google/gemini-4-carbon", "~google/gemini-carbon-latest"] },
      { "all": ["gemini", "3\\.8", "\\bflash\\b"], "candidates": ["google/gemini-3.8-flash"] },
      { "all": ["gemini", "3\\.7", "\\bflash\\b"], "candidates": ["google/gemini-3.7-flash"] },
      {
        "any": ["browser\\s*subagent", "gemini\\s*flash\\s*worker", "gemini\\s*flash\\s*\\(compaction\\)"],
        "candidates": ["google/gemini-3.7-flash", "google/gemini-3.8-flash"]
      },
      { "all": ["gemini", "3\\.1", "\\bpro\\b"], "candidates": ["google/gemini-3.1-pro", "google/gemini-3.1-pro-preview"] },
      { "all": ["gpt-?oss.*120b"], "candidates": ["openai/gpt-oss-120b"] }
    ]
  }/*PRICING_CATALOG_JSON_END*/;

  var App = global.AgyApp = global.AgyApp || {};
  App.PRICING_CATALOG = CATALOG;
})(typeof window !== 'undefined' ? window : globalThis);
