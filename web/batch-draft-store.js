// IndexedDB keeps unsaved File objects local; no credentials or remote writes.
let database;
function open(){return database||=(new Promise((resolve,reject)=>{const request=indexedDB.open('minimax-batch-drafts',1);request.onupgradeneeded=()=>request.result.createObjectStore('drafts');request.onsuccess=()=>resolve(request.result);request.onerror=()=>reject(request.error);}));}
export async function storeBatchDraft(key,value){const db=await open();return new Promise((resolve,reject)=>{const tx=db.transaction('drafts','readwrite');if(value===null)tx.objectStore('drafts').delete(key);else tx.objectStore('drafts').put(value,key);tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error);});}
export async function loadBatchDraft(key){const db=await open();return new Promise((resolve,reject)=>{const request=db.transaction('drafts').objectStore('drafts').get(key);request.onsuccess=()=>resolve(request.result);request.onerror=()=>reject(request.error);});}
