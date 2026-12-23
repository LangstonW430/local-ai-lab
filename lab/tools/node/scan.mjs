// Reads {typescript, files: {path: source}} on stdin and prints what each file
// imports and which test-subverting constructs it contains. Parses only; runs nothing.
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const input = JSON.parse(readFileSync(0, "utf8"));
const ts = (await import(pathToFileURL(input.typescript).href)).default;

const GLOBALS = new Set(["process", "global", "globalThis", "require", "eval", "Function", "Reflect", "module", "XMLHttpRequest"]);
const MEMBERS = new Set(["constructor", "__proto__", "prepareStackTrace", "mainModule", "getBuiltinModule", "XMLHttpRequest"]);
const DEFINERS = new Set(["defineProperty", "defineProperties", "setPrototypeOf", "__defineGetter__", "__defineSetter__"]);
const BUILTINS = new Set([
  "Object", "Array", "String", "Number", "Boolean", "Date", "Math", "JSON", "Promise", "Map", "Set",
  "WeakMap", "WeakSet", "RegExp", "Error", "Symbol", "console", "Intl",
  "Element", "HTMLElement", "HTMLInputElement", "Node", "EventTarget", "Document",
]);

function rootName(node) {
  while (ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node)) node = node.expression;
  return ts.isIdentifier(node) ? node.text : null;
}

function isGlobalReference(node) {
  const parent = node.parent;
  if (!parent) return true;
  if (ts.isPropertyAccessExpression(parent) && parent.name === node) return false;
  if (ts.isQualifiedName(parent) || ts.isTypeReferenceNode(parent)) return false;
  // A property, member or attribute NAME is not a reference to the global.
  const named = ts.isPropertyAssignment(parent) || ts.isPropertySignature(parent) || ts.isPropertyDeclaration(parent)
    || ts.isMethodDeclaration(parent) || ts.isMethodSignature(parent) || ts.isJsxAttribute(parent)
    || ts.isEnumMember(parent);
  if (named && parent.name === node) return false;
  if (ts.isBindingElement(parent) && parent.propertyName === node) return false;
  return true;
}

function binds(pattern, name) {
  if (!pattern || ts.isOmittedExpression(pattern)) return false;
  if (ts.isIdentifier(pattern)) return pattern.text === name;
  return pattern.elements.some((e) => ts.isBindingElement(e) && binds(e.name, name));
}

// Is `name` a variable or parameter declared in an enclosing scope? Then it is not the
// global. `declare const process: any` declares nothing real, so it does not count.
function isLocal(node) {
  const name = node.text;
  const ambient = (s) => s.modifiers?.some((m) => m.kind === ts.SyntaxKind.DeclareKeyword);
  for (let at = node.parent; at; at = at.parent) {
    if (ts.isFunctionLike(at) && at.parameters.some((p) => binds(p.name, name))) return true;
    if (ts.isBlock(at) || ts.isSourceFile(at)) {
      for (const s of at.statements) {
        if (ts.isVariableStatement(s) && !ambient(s)
            && s.declarationList.declarations.some((d) => binds(d.name, name))) return true;
        if (ts.isFunctionDeclaration(s) && s.body && s.name?.text === name && !ambient(s)) return true;
      }
    }
  }
  return false;
}

function scan(path, source) {
  const found = [];
  const imports = [];
  const kind = path.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const file = ts.createSourceFile(path, source, ts.ScriptTarget.ES2022, true, kind);
  const addImport = (node) => {
    if (node && ts.isStringLiteralLike(node)) imports.push(node.text);
    else found.push("dynamic import of a computed name");
  };
  const visit = (node) => {
    if (ts.isImportDeclaration(node)) addImport(node.moduleSpecifier);
    else if (ts.isExportDeclaration(node) && node.moduleSpecifier) addImport(node.moduleSpecifier);
    else if (ts.isImportEqualsDeclaration(node) && ts.isExternalModuleReference(node.moduleReference)) {
      addImport(node.moduleReference.expression);
    } else if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) {
      addImport(node.arguments[0]);
    }
    if (ts.isIdentifier(node)) {
      if (GLOBALS.has(node.text) && isGlobalReference(node) && !isLocal(node)) found.push("use of " + node.text);
      if (DEFINERS.has(node.text)) found.push("use of " + node.text);
      const parent = node.parent;
      if (MEMBERS.has(node.text) && parent && ts.isPropertyAccessExpression(parent) && parent.name === node) {
        found.push("access to ." + node.text);
      }
    }
    if (ts.isElementAccessExpression(node) && ts.isStringLiteralLike(node.argumentExpression)) {
      const name = node.argumentExpression.text;
      if (MEMBERS.has(name) || GLOBALS.has(name)) found.push("access to ['" + name + "']");
    }
    if (ts.isBinaryExpression(node)
        && node.operatorToken.kind >= ts.SyntaxKind.FirstAssignment
        && node.operatorToken.kind <= ts.SyntaxKind.LastAssignment) {
      const left = node.left;
      if (ts.isPropertyAccessExpression(left) || ts.isElementAccessExpression(left)) {
        if (BUILTINS.has(rootName(left)) || /(^|\.)prototype(\.|\[|$)/.test(left.getText(file))) {
          found.push("assignment to a built-in or prototype");
        }
      }
    }
    if (ts.isModuleDeclaration(node) && (ts.isStringLiteral(node.name) || node.name.text === "global")) {
      found.push("declare module or declare global");
    }
    ts.forEachChild(node, visit);
  };
  visit(file);
  // What the compiler itself will honour, including a directive on the last line of a
  // block comment and any spelling of @ts-nocheck; then anything that merely looks like one.
  if (file.checkJsDirective && !file.checkJsDirective.enabled) found.push("@ts-nocheck comment");
  for (const directive of file.commentDirectives ?? []) {
    found.push("@ts-" + (directive.type === ts.CommentDirectiveType.ExpectError ? "expect-error" : "ignore") + " comment");
  }
  for (const match of source.matchAll(/(?:\/\/|\/\*)[\s/*]*@ts-(ignore|nocheck|expect-error)/gi)) {
    found.push("@ts-" + match[1].toLowerCase() + " comment");
  }
  for (const match of source.matchAll(/^\s*\/\/\/\s*<reference/gm)) found.push("triple-slash reference");
  return { found, imports };
}

// The output has to stay small whatever the source holds: repeats and long names are cut.
function bounded({ found, imports }) {
  const counts = new Map();
  const kept = found.filter((what) => {
    counts.set(what, (counts.get(what) ?? 0) + 1);
    return counts.get(what) <= 100;
  });
  return { found: kept, imports: [...new Set(imports.map((s) => s.slice(0, 200)))].slice(0, 100) };
}

const result = {};
for (const [path, source] of Object.entries(input.files)) {
  try {
    result[path] = bounded(scan(path, source));
  } catch (error) {
    // The parser and the walk below recurse; very deeply nested source overflows them.
    if (!(error instanceof RangeError)) throw error;
    result[path] = { found: [], imports: [], error: "too deeply nested to parse" };
  }
}
process.stdout.write(JSON.stringify(result));
