var N="celiac-v5",F=["./","index.html","manifest.webmanifest","icon-192.png","icon-512.png"];
self.addEventListener("install",function(e){self.skipWaiting();e.waitUntil(caches.open(N).then(function(c){return c.addAll(F)}))});
self.addEventListener("activate",function(e){e.waitUntil(caches.keys().then(function(k){return Promise.all(k.filter(function(n){return n!==N}).map(function(n){return caches.delete(n)}))}).then(function(){return self.clients.claim()}))});
self.addEventListener("fetch",function(e){
 var r=e.request,u=r.url;
 if(r.method!=="GET")return;
 if(u.indexOf(self.location.origin)!==0)return;
 if(u.indexOf("?v=")>-1)return;
 if(u.indexOf("/data/")>-1&&u.indexOf("cities.json")<0&&u.indexOf("index.json")<0)return;
 e.respondWith(fetch(new Request(u,{cache:"no-cache",credentials:"same-origin"})).then(function(res){if(res&&res.ok){var c=res.clone();caches.open(N).then(function(x){x.put(r,c)})}return res}).catch(function(){return caches.match(r,{ignoreSearch:true})}));
});
