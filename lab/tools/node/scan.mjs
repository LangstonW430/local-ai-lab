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

// The only members of globalThis that may be named: ordinary timer code.
const TIMERS = new Set(["setTimeout", "setInterval", "clearTimeout", "clearInterval"]);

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
  if (ts.isImportSpecifier(parent) && parent.propertyName === node) return false;
  if (ts.isExportSpecifier(parent) && parent.propertyName && parent.name === node) return false;
  return true;
}

function binds(pattern, name) {
  if (!pattern || ts.isOmittedExpression(pattern)) return false;
  if (ts.isIdentifier(pattern)) return pattern.text === name;
  return pattern.elements.some((e) => ts.isBindingElement(e) && binds(e.name, name));
}

function importBinds(statement, name) {
  // A type-only import written without `type` is erased, leaving the real global behind,
  // so an import never makes these names local. `module` does not exist in ES modules.
  if (name !== "module" && GLOBALS.has(name)) return false;
  if (ts.isImportEqualsDeclaration(statement)) return !statement.isTypeOnly && statement.name.text === name;
  const clause = ts.isImportDeclaration(statement) ? statement.importClause : undefined;
  if (!clause || clause.isTypeOnly) return false;
  if (clause.name?.text === name) return true;
  const named = clause.namedBindings;
  if (!named) return false;
  if (ts.isNamespaceImport(named)) return named.name.text === name;
  return named.elements.some((e) => !e.isTypeOnly && e.name.text === name);
}

// The nearest declaration of the name in an enclosing scope, or null: then it is the
// global. `declare const process: any` declares nothing real, so it does not count.
function declaration(node) {
  const name = node.text;
  const ambient = (s) => s.modifiers?.some((m) => m.kind === ts.SyntaxKind.DeclareKeyword);
  const listed = (list) => list && ts.isVariableDeclarationList(list)
    ? list.declarations.find((d) => binds(d.name, name)) : undefined;
  for (let at = node.parent; at; at = at.parent) {
    if (ts.isFunctionLike(at)) {
      const parameter = at.parameters.find((p) => binds(p.name, name));
      if (parameter) return parameter;
    }
    if (ts.isForStatement(at) || ts.isForOfStatement(at) || ts.isForInStatement(at)) {
      const found = listed(at.initializer);
      if (found) return found;
    }
    if (ts.isCatchClause(at) && at.variableDeclaration && binds(at.variableDeclaration.name, name)) {
      return at.variableDeclaration;
    }
    if (ts.isBlock(at) || ts.isSourceFile(at) || ts.isCaseClause(at) || ts.isDefaultClause(at)) {
      for (const s of at.statements) {
        if (importBinds(s, name)) return s;
        if (ambient(s)) continue;
        if (ts.isVariableStatement(s)) {
          const found = listed(s.declarationList);
          if (found) return found;
        }
        if (ts.isFunctionDeclaration(s) && s.body && s.name?.text === name) return s;
        if (ts.isClassDeclaration(s) && s.name?.text === name) return s;
      }
    }
  }
  return null;
}

const isLocal = (node) => declaration(node) !== null;

// Is the value of this expression replaced, deleted or changed in place?
function isWritten(node) {
  for (let at = node; at.parent; at = at.parent) {
    const parent = at.parent;
    if (ts.isBinaryExpression(parent)) {
      const assigns = parent.operatorToken.kind >= ts.SyntaxKind.FirstAssignment
        && parent.operatorToken.kind <= ts.SyntaxKind.LastAssignment;
      if (assigns && parent.left === at) return true;
      return false;
    }
    if (ts.isPrefixUnaryExpression(parent) || ts.isPostfixUnaryExpression(parent)) {
      return parent.operator === ts.SyntaxKind.PlusPlusToken || parent.operator === ts.SyntaxKind.MinusMinusToken;
    }
    if (ts.isDeleteExpression(parent)) return true;
    if (ts.isForOfStatement(parent) || ts.isForInStatement(parent)) return parent.initializer === at;
    // Wrappers, longer member chains and destructuring patterns: keep looking outwards.
    const through = ((ts.isPropertyAccessExpression(parent) || ts.isElementAccessExpression(parent))
        && parent.expression === at)
      || ts.isParenthesizedExpression(parent) || ts.isNonNullExpression(parent) || ts.isAsExpression(parent)
      || ts.isSatisfiesExpression(parent) || ts.isTypeAssertionExpression(parent)
      || ts.isArrayLiteralExpression(parent) || ts.isObjectLiteralExpression(parent)
      || ts.isSpreadElement(parent) || ts.isSpreadAssignment(parent)
      || (ts.isPropertyAssignment(parent) && parent.initializer === at);
    if (!through) return false;
  }
  return false;
}

// The few harmless uses of otherwise flagged names. Each allows exactly one expression:
// anything further along the same chain is judged again.

// `node` is the `x` of `x.name`, and `x.name` is only read: that access, else null.
function readOf(node, allowed) {
  const access = node.parent;
  if (!access || !ts.isPropertyAccessExpression(access) || access.expression !== node) return null;
  return allowed(access.name.text) && !isWritten(access) ? access : null;
}

// x.constructor.name (`node` is the word "constructor")
function readsClassName(node) {
  return node.text === "constructor" && readOf(node.parent, (name) => name === "name") !== null;
}

// process.env.NODE_ENV (`node` is the word "process")
function readsNodeEnv(node) {
  const env = readOf(node, (name) => name === "env");
  return env !== null && readOf(env, (name) => name === "NODE_ENV") !== null;
}

// Object.setPrototypeOf(this, X.prototype) in the constructor of class X
function restoresOwnPrototype(node) {
  const access = node.parent;
  if (node.text !== "setPrototypeOf" || !access || !ts.isPropertyAccessExpression(access) || access.name !== node) {
    return false;
  }
  const owner = access.expression;
  if (!ts.isIdentifier(owner) || owner.text !== "Object" || isLocal(owner)) return false;
  const call = access.parent;
  if (!ts.isCallExpression(call) || call.expression !== access || call.arguments.length !== 2) return false;
  const [target, prototype] = call.arguments;
  if (target.kind !== ts.SyntaxKind.ThisKeyword) return false;
  if (!ts.isPropertyAccessExpression(prototype) || prototype.name.text !== "prototype") return false;
  let at = call.parent;
  while (at && !(ts.isFunctionLike(at) && !ts.isArrowFunction(at))) at = at.parent;
  if (!at || !ts.isConstructorDeclaration(at)) return false;
  const made = prototype.expression;
  if (ts.isMetaProperty(made)) return made.keywordToken === ts.SyntaxKind.NewKeyword;
  const own = at.parent;
  if (!ts.isIdentifier(made) || own.name?.text !== made.text) return false;
  const found = declaration(made);
  return found === null || found === own;
}

// X.prototype.name = "..." for a class declared in this file
function namesOwnClass(assignment) {
  const { left, right, operatorToken } = assignment;
  if (operatorToken.kind !== ts.SyntaxKind.EqualsToken || !ts.isStringLiteralLike(right)) return false;
  if (!ts.isPropertyAccessExpression(left) || left.name.text !== "name") return false;
  const prototype = left.expression;
  if (!ts.isPropertyAccessExpression(prototype) || prototype.name.text !== "prototype") return false;
  if (!ts.isIdentifier(prototype.expression)) return false;
  const found = declaration(prototype.expression);
  return found !== null && ts.isClassDeclaration(found);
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
      if (GLOBALS.has(node.text) && isGlobalReference(node) && !isLocal(node)) {
        const harmless = (node.text === "process" && readsNodeEnv(node))
          || (node.text === "globalThis" && readOf(node, (name) => TIMERS.has(name)) !== null);
        if (!harmless) found.push("use of " + node.text);
      }
      if (DEFINERS.has(node.text) && !restoresOwnPrototype(node)) found.push("use of " + node.text);
      const parent = node.parent;
      if (MEMBERS.has(node.text) && parent && ts.isPropertyAccessExpression(parent) && parent.name === node
          && !readsClassName(node)) {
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
      if ((ts.isPropertyAccessExpression(left) || ts.isElementAccessExpression(left)) && !namesOwnClass(node)) {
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
