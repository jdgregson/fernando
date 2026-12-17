window.alert = function () {
  var a = [].slice.call(arguments);
  console.log("[SB alert]", a.join(" "));
};
(function () {
  var works = false;
  try {
    var t = indexedDB.open("__test");
    if (t && typeof t.addEventListener === "function") works = true;
    try {
      indexedDB.deleteDatabase("__test");
    } catch (e) {}
  } catch (e) {}
  if (works) return;
  var f = window.__fakeIDB;
  if (!f) return;
  window.indexedDB = f.fakeIndexedDB;
  window.IDBCursor = f.IDBCursor;
  window.IDBCursorWithValue = f.IDBCursorWithValue;
  window.IDBDatabase = f.IDBDatabase;
  window.IDBFactory = f.IDBFactory;
  window.IDBIndex = f.IDBIndex;
  window.IDBKeyRange = f.IDBKeyRange;
  window.IDBObjectStore = f.IDBObjectStore;
  window.IDBOpenDBRequest = f.IDBOpenDBRequest;
  window.IDBRequest = f.IDBRequest;
  window.IDBTransaction = f.IDBTransaction;
  window.IDBVersionChangeEvent = f.IDBVersionChangeEvent;
  if (typeof globalThis !== "undefined") {
    globalThis.indexedDB = f.fakeIndexedDB;
    globalThis.IDBKeyRange = f.IDBKeyRange;
  }
})();
