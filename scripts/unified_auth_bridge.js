// scratch/unified_auth_bridge.js
// Single unified offline auth bridge for takt op. Symphony

Java.perform(function() {
    console.log("[*] [AuthBridge] Injected into process.");

    // Ensure Java.classFactory.loader points to the app's ClassLoader (not GMS) under ZygiskFrida
    try {
        Java.use("com.dena.lcx.sdk.internal.core.DataContainer");
    } catch (e) {
        try {
            var loaders = Java.enumerateClassLoadersSync();
            for (var i = 0; i < loaders.length; i++) {
                try {
                    loaders[i].findClass("com.dena.lcx.sdk.internal.core.DataContainer");
                    Java.classFactory.loader = loaders[i];
                    console.log("[+] [AuthBridge] Switched ClassLoader to app loader.");
                    break;
                } catch (e2) {}
            }
        } catch (e3) {}
    }

    try {
        var Os = Java.use("android.system.Os");
        var File = Java.use("java.io.File");
        var appRoots = "/data/data/com.dgames.g65002002.google/files/roots.pem";
        var tmpRoots = "/data/local/tmp/roots.pem";
        var rootsPath = File.$new(appRoots).canRead() ? appRoots : tmpRoots;
        Os.setenv("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", rootsPath, true);
        Os.setenv("GRPC_VERBOSITY", "INFO", true);
        console.log("[+] [AuthBridge] Configured GRPC_DEFAULT_SSL_ROOTS_FILE_PATH=" + Os.getenv("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH") + " canRead=" + File.$new(rootsPath).canRead());
    } catch (e) {
        console.log("[-] [AuthBridge] Failed to setenv: " + e);
    }

    // Java SSL/TLS trust-all bypass for self-signed server.crt on HTTPS (8443)
    try {
        var X509TrustManager = Java.use("javax.net.ssl.X509TrustManager");
        var SSLContext = Java.use("javax.net.ssl.SSLContext");
        var TrustManager = Java.registerClass({
            name: "dev.offline.TrustAllManager",
            implements: [X509TrustManager],
            methods: {
                checkClientTrusted: function(chain, authType) {},
                checkServerTrusted: function(chain, authType) {},
                getAcceptedIssuers: function() { return []; }
            }
        });
        var TrustManagers = [TrustManager.$new()];
        SSLContext.init.overload("[Ljavax.net.ssl.KeyManager;", "[Ljavax.net.ssl.TrustManager;", "java.security.SecureRandom").implementation = function(km, tm, sr) {
            this.init(km, TrustManagers, sr);
        };
        try {
            var TrustManagerImpl = Java.use("com.android.org.conscrypt.TrustManagerImpl");
            TrustManagerImpl.verifyChain.implementation = function(untrustedChain, trustAnchorChain, host, clientAuth, ocspData, tlsSctData) {
                return untrustedChain;
            };
        } catch (e2) {}
        try {
            var HttpsURLConnection = Java.use("javax.net.ssl.HttpsURLConnection");
            var HostnameVerifier = Java.use("javax.net.ssl.HostnameVerifier");
            var AllowAllVerifier = Java.registerClass({
                name: "dev.offline.AllowAllHostnameVerifier",
                implements: [HostnameVerifier],
                methods: {
                    verify: function(hostname, session) { return true; }
                }
            });
            HttpsURLConnection.setDefaultHostnameVerifier(AllowAllVerifier.$new());
            HttpsURLConnection.setHostnameVerifier.implementation = function(verifier) {};
        } catch (e3) {}
        console.log("[+] [AuthBridge] Java SSL/TLS trust-all bypass active.");
    } catch (e) {
        console.log("[-] [AuthBridge] Failed to install SSL bypass: " + e);
    }

    // Log DNS lookups to diagnose EAI_NODATA hostnames
    try {
        var InetAddress = Java.use("java.net.InetAddress");
        InetAddress.getAllByName.overload("java.lang.String").implementation = function(host) {
            console.log("[DNS] getAllByName(" + host + ")");
            return this.getAllByName(host);
        };
        InetAddress.getByName.overload("java.lang.String").implementation = function(host) {
            console.log("[DNS] getByName(" + host + ")");
            return this.getByName(host);
        };
        console.log("[+] [AuthBridge] InetAddress DNS logging active.");
    } catch (e) {
        console.log("[-] [AuthBridge] Failed to hook InetAddress: " + e);
    }

    // Log URL.openConnection() and check roots.pem readability
    try {
        var File = Java.use("java.io.File");
        var rootsFile = File.$new("/data/data/com.dgames.g65002002.google/files/roots.pem");
        console.log("[+] [AuthBridge] roots.pem exists=" + rootsFile.exists() + " canRead=" + rootsFile.canRead() + " len=" + rootsFile.length());
        var URL = Java.use("java.net.URL");
        URL.openConnection.overload().implementation = function() {
            console.log("[HTTP] URL.openConnection(" + this.toString() + ")");
            return this.openConnection();
        };
        console.log("[+] [AuthBridge] URL.openConnection logging active.");
    } catch (e) {
        console.log("[-] [AuthBridge] Failed to hook URL.openConnection: " + e);
    }

    // Native libc.so getaddrinfo & connect hooks for libunity.so / libgrpc_csharp_ext.so
    try {
        var getaddrinfoPtr = Module.findExportByName("libc.so", "getaddrinfo");
        if (getaddrinfoPtr) {
            Interceptor.attach(getaddrinfoPtr, {
                onEnter: function(args) {
                    var node = args[0].isNull() ? "" : args[0].readUtf8String();
                    var service = args[1].isNull() ? "" : args[1].readUtf8String();
                    if (node && node.indexOf("aliyuncs") === -1) {
                        console.log("[NativeDNS] getaddrinfo(" + node + ", " + service + ")");
                    }
                }
            });
        }
        var connectPtr = Module.findExportByName("libc.so", "connect");
        if (connectPtr) {
            Interceptor.attach(connectPtr, {
                onEnter: function(args) {
                    var sa = args[1];
                    if (sa.isNull()) return;
                    var family = sa.readU16();
                    if (family === 2) { // AF_INET
                        var port = ((sa.add(2).readU8() << 8) | sa.add(3).readU8());
                        if (port === 443 || port === 80 || port === 50051 || port === 50052 || port === 8080 || port === 8443) {
                            var ip = sa.add(4).readU8() + "." + sa.add(5).readU8() + "." + sa.add(6).readU8() + "." + sa.add(7).readU8();
                            console.log("[NativeNET] connect(" + ip + ":" + port + ")");
                        }
                    }
                }
            });
        }
        console.log("[+] [AuthBridge] Native libc getaddrinfo/connect hooks active.");
    } catch (e) {
        console.log("[-] [AuthBridge] Failed to hook libc: " + e);
    }

    // Hook UnityPlayer.UnitySendMessage to log & normalize errorCode
    try {
        var UnityPlayerCls = Java.use("com.unity3d.player.UnityPlayer");
        UnityPlayerCls.UnitySendMessage.overload("java.lang.String", "java.lang.String", "java.lang.String").implementation = function(go, method, msg) {
            console.log("[UnitySendMessage] (" + go + ", " + method + ", " + msg + ")");
            try {
                var obj = JSON.parse(msg);
                if (obj && obj.errorCode !== undefined && obj.errorCode !== null && String(obj.errorCode) !== "" && !/^-?\d+$/.test(String(obj.errorCode))) {
                    console.log("[!] [UnitySendMessage] Normalizing non-integer errorCode: " + obj.errorCode);
                    obj.errorCode = "0";
                    msg = JSON.stringify(obj);
                }
            } catch (e) {}
            return this.UnitySendMessage(go, method, msg);
        };
        console.log("[+] [AuthBridge] UnityPlayer.UnitySendMessage hook active.");
    } catch (e) {
        console.log("[-] [AuthBridge] Failed to hook UnitySendMessage: " + e);
    }

    // Hook il2cpp_exception_from_name_msg to catch C# FormatException
    try {
        var excPtr = Process.getModuleByName("libil2cpp.so").findExportByName("il2cpp_exception_from_name_msg");
        if (excPtr) {
            Interceptor.attach(excPtr, {
                onEnter: function(args) {
                    var ns = args[1].isNull() ? "" : args[1].readUtf8String();
                    var name = args[2].isNull() ? "" : args[2].readUtf8String();
                    var msg = args[3].isNull() ? "" : args[3].readUtf8String();
                    if (name.indexOf("FormatException") !== -1) {
                        console.log("[IL2CPP] " + ns + "." + name + ": " + msg);
                    }
                }
            });
            console.log("[+] [AuthBridge] il2cpp_exception_from_name_msg hook active.");
        }
    } catch (e) {
        console.log("[-] [AuthBridge] Failed to hook il2cpp_exception_from_name_msg: " + e);
    }

    try {
        var il2cppMod = Process.findModuleByName("libil2cpp.so");
        if (il2cppMod) {
            console.log("[+] [MemoryInspection] libil2cpp base: " + il2cppMod.base + " size: " + il2cppMod.size);
            var target1 = il2cppMod.base.add(0x02faaf94);
            var target2 = il2cppMod.base.add(0x02faa4bc);
            console.log("[+] [MemoryInspection] Hexdump target1 (0x02faaf94 - 0x30):");
            console.log(hexdump(target1.sub(0x30), { length: 0x80 }));
            console.log("[+] [MemoryInspection] Hexdump target2 (0x02faa4bc - 0x30):");
            console.log(hexdump(target2.sub(0x30), { length: 0x80 }));
        }
    } catch (e) {
        console.log("[-] [MemoryInspection] Error: " + e);
    }

    var DataContainer = Java.use("com.dena.lcx.sdk.internal.core.DataContainer");
    var LCXUser = Java.use("com.dena.lcx.sdk.LCXUser");
    var SDKEventHandler = Java.use("com.dena.lcx.unity.SDKEventHandler");
    var MessageManager = Java.use("com.dena.lcx.unity.MessageManager");
    var UnityPlayer = Java.use("com.unity3d.player.UnityPlayer");
    var Result = Java.use("com.dena.lcx.unity.Result");

    // Hook Result.toJsonString() to log and normalize errorCode for all synchronous SDKEventHandler returns
    try {
        var toJsonString = Result.toJsonString.overload();
        toJsonString.implementation = function() {
            var json = toJsonString.call(this);
            try {
                var parsed = JSON.parse(json);
                if (parsed && parsed.errorCode !== undefined && parsed.errorCode !== null) {
                    var ec = String(parsed.errorCode);
                    if (ec !== "" && !/^-?\d+$/.test(ec)) {
                        console.log("[!] [AuthBridge] Normalizing non-integer errorCode in Result.toJsonString(): " + JSON.stringify(ec));
                        parsed.errorCode = "0";
                        json = JSON.stringify(parsed);
                    }
                }
            } catch (e) {}
            console.log("[Result.toJsonString] -> " + json);
            return json;
        };
        console.log("[+] [AuthBridge] Result.toJsonString hook active.");
    } catch (e) {
        console.log("[-] [AuthBridge] Failed to hook Result.toJsonString: " + e);
    }

    var user = LCXUser.$new();
    user.setLcxUserId("10001");
    user.setSignInSessionId("OFFLINE_SESSION_10001");
    user.setRegisteredAt(int64("1792215500000"));

    function setupAuthState() {
        try {
            var dc = DataContainer.getInstance();
            dc.saveAuthInfo("OFFLINE_SESSION_TOKEN_10001", "10001", "GOOGLE");
            dc.setAccessToken("OFFLINE_ACCESS_TOKEN_10001");
            dc.setLCXUser(user);
            SDKEventHandler.lcxUser.value = user;
            console.log("[+] [AuthBridge] Auth state configured. isSignedIn=" + dc.isSignedIn());
        } catch (e) {
            console.log("[-] [AuthBridge] setupAuthState error: " + e);
        }
    }

    // 1. Hook getIdToken
    SDKEventHandler.getIdToken.implementation = function(activity) {
        console.log("[*] [AuthBridge] SDKEventHandler.getIdToken called by Unity!");
        setupAuthState();
        var res = Result.$new("OFFLINE_LCX_ID_TOKEN_10001", null, null, null);
        var resStr = res.toJsonString();
        console.log("[+] [AuthBridge] Returning id token: " + resStr);
        return resStr;
    };

    // 2. Hook establishSession & signIn
    SDKEventHandler.establishSession.implementation = function(activity, storeType) {
        console.log("[*] [AuthBridge] SDKEventHandler.establishSession called: " + storeType);
        setupAuthState();
        var innerData = JSON.stringify({
            lcxUserId: "10001",
            registeredAt: 1792215500000,
            signInSessionId: "OFFLINE_SESSION_10001"
        });
        return Result.$new(innerData, null, null, null).toJsonString();
    };

    SDKEventHandler.signIn.implementation = function(activity, storeType, userId) {
        console.log("[*] [AuthBridge] SDKEventHandler.signIn called: " + storeType);
        setupAuthState();
        var innerData = JSON.stringify({
            lcxUserId: "10001",
            registeredAt: 1792215500000,
            signInSessionId: "OFFLINE_SESSION_10001"
        });
        return Result.$new(innerData, null, null, null).toJsonString();
    };

    function sendSignInComplete() {
        setupAuthState();
        var innerData = JSON.stringify({
            lcxUserId: "10001",
            registeredAt: 1792215500000,
            signInSessionId: "OFFLINE_SESSION_10001"
        });
        var msg = {
            methodName: "OnSignInComplete",
            message: JSON.stringify({
                status: "OK",
                data: innerData
            })
        };
        var rawPayload = JSON.stringify(msg);
        console.log("[*] [AuthBridge] Sending OnSignInComplete to Unity...");
        UnityPlayer.UnitySendMessage("LCXSDK", "NativeBridgeCallback", rawPayload);
        console.log("[+] [AuthBridge] OnSignInComplete dispatched!");
    }

    var signInCompleted = false;

    // 3. Hook MessageManager.sendMessage to monitor lifecycle events
    var sendMessage = MessageManager.sendMessage.overload("java.lang.String", "java.lang.String");
    sendMessage.implementation = function(methodName, json) {
        console.log("[*] [AuthBridge] MessageManager.sendMessage: " + methodName + " -> " + json);
        try {
            var parsedMsg = JSON.parse(json);
            if (parsedMsg && parsedMsg.errorCode !== undefined && parsedMsg.errorCode !== null && String(parsedMsg.errorCode) !== "" && !/^-?\d+$/.test(String(parsedMsg.errorCode))) {
                console.log("[!] [AuthBridge] Normalizing non-integer errorCode in " + methodName + ": " + parsedMsg.errorCode);
                parsedMsg.errorCode = "0";
                json = JSON.stringify(parsedMsg);
            }
        } catch (e) {}
        if (methodName === "OnSignInComplete") {
            signInCompleted = true;
            console.log("[+] [AuthBridge] Native SDK sent OnSignInComplete naturally.");
        }

        if (methodName === "OnInitComplete" && json.indexOf('"status":"NG"') !== -1) {
            console.log("[!] [AuthBridge] Overriding NG OnInitComplete with OK payload!");
            json = JSON.stringify({
                status: "OK",
                data: JSON.stringify({
                    affCode: "GOOGLE65002002",
                    androidId: "3c335d9171fd341c",
                    appVersion: "1.2.217",
                    bundleSeedId: "ba77e8506745868927799ce98857c208d54d9499",
                    carrier: "",
                    countryCode: "US",
                    deviceId: "3c335d9171fd341c",
                    deviceName: "SM-A528B",
                    lcxServerDomain: "https://lcx-prod-dot-score.mobage.world",
                    locale: "en-US",
                    logLevel: 0,
                    manufacturer: "Samsung",
                    networkType: "wifi",
                    osVersion: "12",
                    packageName: "com.dgames.g65002002.google",
                    paymentStoreType: "GOOGLE",
                    requeststamp: "d35d4d0c38493584b2bc66e7a2783c15",
                    sandbox: false,
                    sdkVersion: "2.9.1",
                    serverAppId: "65002002",
                    timezone: "Asia/Bangkok"
                })
            });
        }

        var result = sendMessage.call(this, methodName, json);

        if (methodName === "OnInitComplete") {
            console.log("[+] [AuthBridge] OnInitComplete detected! Scheduling OnSignInComplete check (500ms)...");
            setTimeout(function() {
                if (!signInCompleted) {
                    console.log("[*] [AuthBridge] Fallback: OnSignInComplete not sent naturally, dispatching now...");
                    sendSignInComplete();
                    signInCompleted = true;
                } else {
                    console.log("[+] [AuthBridge] OnSignInComplete already sent naturally. Skipping redundant dispatch.");
                }
            }, 500);
        }
        return result;
    };

    // 4. Hook LCX Product, Wallet and Balance query methods to prevent network calls/errors
    // Monthly-pass, Battle Pass, PopGift, and Return-shop UIs query LCX products unconditionally;
    // keep all ShopProductMaster LCX display entries priced in Free Echomond while purchases stay server-side.
    var OFFLINE_PRODUCT_PRICES = {
        "bp":680,"bugei158":1580,"concert":400,"dia1100":1980,"dia2000":3280,"dia300":300,"dia4500":6480,"dia60":60,"dia700":980,
        "ex001":1500,"ex002":1500,"ex003":1450,"ex004":2450,"ex005":500,"ex006":1500,"ex007":1500,"ex008":1500,"ex009":2000,
        "ex010":1500,"ex011":1500,"ex012":1500,"ex013":1500,"ex014":1500,"ex015":1500,"ex016":2000,"ex017":2000,"ex018":2000,
        "ex019":2000,"ex020":2000,"ex021":2000,"ex022":4900,"ex023":2450,"ex024":1000,"ex025":400,"ex026":500,"ex027":650,
        "ex028":2000,"ex029":5000,"ex030":1500,"ex031":3000,"ex032":10000,"ex033":2000,"ex034":2000,"ex035":2000,"ex036":2000,
        "ex037":2000,"ex038":2000,"ex039":4900,"ex040":2450,"ex041":1000,"ex042":400,"ex043":300,"ex044":750,"ex045":1500,
        "hesheng18":180,"hesheng68":680,"huigui30":300,"huigui6":60,"huigui98":980,"lbm1":0,"libao128":1280,"libao168":1680,
        "libao50":500,"libao6":60,"libao68":680,"lv10":330,"lv20":750,"lv30":1000,"lv40":1500,"lv50":2000,"lv60":2500,
        "month":300,"monthnew":300,"new45":450,"new68":680,"newpack001":80,"newpack002":500,"newpack003":1700,
        "pack001":500,"pack002":330,"pack003":1950,"pack004":2000,"pack005":750,"pack006":1000,"pack007":500,"pack008":1000,
        "pack009":3000,"pack010":2000,"pack011":2000,"pack012":2000,"pack013":2000,"pack014":5000,"pack015":500,"pack016":330,
        "pack017":750,"pack018":1000,"pack019":1500,"pack020":2500,"pack021":5000,"pack022":1800,"pack023":1800,"pack024":300,
        "pack025":750,"pack026":1500,"pack030":5000,"pack031":2000,"pack032":750,"pafan45":450,"pafan68":680,
        "popup001":160,"popup002":240,"popup003":330,"popup004":330,"popup005":750,"popup006":1000,"popup007":1500,"popup008":2000,"popup009":2500,
        "qiaofann68":680,"qiaofanni45":450,"qingdian18":180,"qingdian68":680,"story2":160,"story6":240,"story9":330,
        "tianfang45":450,"tianfang68":680,"xiaoyequ45":450,"xiaoyequ68":680,"xinshou98":980,
        "xyz198":1980,"xyz30":300,"xyz328":3280,"xyz6":60,"xyz648":6480,"xyz98":980,
        "zg198":1980,"zg30":300,"zg328":3280,"zg6":60,"zg648":6480,"zg98":980
    };
    var offlineDisplayProducts = Object.keys(OFFLINE_PRODUCT_PRICES).map(function(pid) {
        var price = OFFLINE_PRODUCT_PRICES[pid];
        return {
            ProductId: pid, productId: pid, product_id: pid, product_sku: pid, id: pid,
            Price: price, price: price,
            priceCode: "Free Echomond", PriceCode: "Free Echomond", price_code: "Free Echomond",
            displayPrice: price + " Free Echomond", DisplayPrice: price + " Free Echomond"
        };
    });

    var readinessReported = false;
    function hookEmptyJsonList(targetMethodName) {
        try {
            if (SDKEventHandler[targetMethodName]) {
                SDKEventHandler[targetMethodName].overloads.forEach(function(ov) {
                    ov.implementation = function() {
                        var values = targetMethodName === "getProductList" ? offlineDisplayProducts : [];
                        console.log("[*] [AuthBridge] SDKEventHandler." + targetMethodName +
                                    " intercepted, returning " + values.length + " offline display entries");
                        var out = Result.$new(JSON.stringify(values), null, null, null).toJsonString();
                        if (!readinessReported && targetMethodName === "getWalletBalances") {
                            readinessReported = true;
                            setTimeout(function() {
                                console.log("[READY] LCX sign-in & wallet ready - safe to click Login");
                            }, 200);
                        }
                        return out;
                    };
                });
                console.log("[+] [AuthBridge] Hooked " + targetMethodName);
            }
        } catch (e) {
            console.log("[-] [AuthBridge] Failed hooking " + targetMethodName + ": " + e);
        }
    }

    [
        "getProductList",
        "getSubscriptionList",
        "getWalletBalances",
        "getUserBalance",
        "getUserBalanceByDate",
        "getIncompletePurchases",
        "getIncompleteSubscriptions",
        "getPurchaseSummary",
        "getSubscriptionRecords",
        "convertWallets",
        "retryIncompletePurchases",
        "retryIncompleteSubscriptions"
    ].forEach(hookEmptyJsonList);

    try {
        if (SDKEventHandler.purchase) {
            SDKEventHandler.purchase.overloads.forEach(function(ov) {
                var sig = ov.argumentTypes.map(function(t) { return t.className; }).join(", ");
                console.log("[+] [AuthBridge] SDKEventHandler.purchase overload(" + sig + ")");
                ov.implementation = function() {
                    var argStrs = [];
                    for (var idx = 0; idx < arguments.length; idx++) {
                        argStrs.push(String(arguments[idx]));
                    }
                    console.log("[*] [AuthBridge] SDKEventHandler.purchase(" + argStrs.join(", ") + ")");
                    var productId = argStrs.length > 1 ? argStrs[1] : "";
                    var txData = JSON.stringify({
                        purchaseSucceedTransactions: [{
                            storeOrderId: "OFFLINE_ORDER_" + Date.now(),
                            productId: productId
                        }],
                        purchaseFailedTransactions: []
                    });
                    return Result.$new(txData, null, null, null).toJsonString();
                };
            });
            console.log("[+] [AuthBridge] Hooked SDKEventHandler.purchase");
        }
    } catch (e) {
        console.log("[-] [AuthBridge] Failed hooking SDKEventHandler.purchase: " + e);
    }

    // 5. Force CriMana H264 BufferOutput mode on Waydroid (avoids SurfaceTexture OMX -1010)
    var criPatchAttempts = 0;
    function enableCriManaH264BufferOutput() {
        try {
            var BufferedReader = Java.use("java.io.BufferedReader");
            var FileReader = Java.use("java.io.FileReader");
            var reader = BufferedReader.$new(FileReader.$new("/proc/self/maps"));
            var criBase = null;
            var line;
            while ((line = reader.readLine()) !== null) {
                if (line.indexOf("libcri_ware_unity.so") !== -1) {
                    var startHex = line.split("-")[0];
                    criBase = ptr(uint64("0x" + startHex));
                    break;
                }
            }
            reader.close();
            if (!criBase) {
                if (criPatchAttempts++ < 15) {
                    setTimeout(function() { Java.perform(enableCriManaH264BufferOutput); }, 500);
                }
                return;
            }
            criBase.add(0x22cdc4).writeS32(1);
            criBase.add(0x22cdc8).writeS32(1);
            var h264Iface = criBase.add(0x222b98).readPointer();
            var vmPtr = criBase.add(0x223710).readPointer();
            if (!vmPtr.isNull()) {
                criBase.add(0x22d808).writePointer(vmPtr);
            }
            var countPtr = criBase.add(0x22d6a0);
            var count = countPtr.readU16();
            var tableBase = criBase.add(0x22d6a8);
            var prevSlots = [];
            var replaced = false;
            for (var j = 0; j < count && j < 16; j++) {
                var s = tableBase.add(j * 0x18);
                var cid = s.readS32();
                var cif = s.add(8).readPointer();
                prevSlots.push(cid + ":0x" + cif.sub(criBase).toString(16));
                if (cid === 5 && !h264Iface.isNull()) {
                    s.add(4).writeS32(0);
                    s.add(8).writePointer(h264Iface);
                    s.add(16).writeU64(0);
                    replaced = true;
                }
            }
            if (!replaced && !h264Iface.isNull() && count < 16) {
                var slot = tableBase.add(count * 0x18);
                slot.writeS32(5);
                slot.add(4).writeS32(0);
                slot.add(8).writePointer(h264Iface);
                slot.add(16).writeU64(0);
                countPtr.writeU16(count + 1);
            }
            var initRefCntPtr = criBase.add(0x22d810);
            if (!h264Iface.isNull() && initRefCntPtr.readS32() <= 0) {
                var env = Java.vm.getEnv();
                var clsSpecs = [
                    [0x22d818, "android/media/MediaCodec"],
                    [0x22d890, "android/media/MediaFormat"],
                    [0x22d8b0, "android/media/MediaCodec$BufferInfo"],
                    [0x22d8d0, "android/media/MediaCodecInfo"],
                    [0x22d8e0, "android/media/MediaCodecInfo$CodecCapabilities"],
                    [0x22d8f0, "android/media/MediaCodecInfo$VideoCapabilities"],
                    [0x22d920, "android/util/Range"],
                    [0x22d938, "java/lang/Integer"],
                    [0x22d948, "java/lang/Double"],
                    [0x22d958, "android/media/MediaCodec$CodecException"],
                    [0x22d978, "android/media/Image"],
                    [0x22d988, "android/media/Image$Plane"],
                ];
                var clsRefs = {};
                for (var cIdx = 0; cIdx < clsSpecs.length; cIdx++) {
                    var cOff = clsSpecs[cIdx][0];
                    var cName = clsSpecs[cIdx][1];
                    var localCls = env.findClass(cName);
                    var globalCls = env.newGlobalRef(localCls);
                    env.deleteLocalRef(localCls);
                    criBase.add(cOff).writePointer(globalCls);
                    clsRefs[cOff] = globalCls;
                }
                var methodSpecs = [
                    [0x22d818, 0x22d820, "createDecoderByType", "(Ljava/lang/String;)Landroid/media/MediaCodec;", true],
                    [0x22d818, 0x22d828, "configure", "(Landroid/media/MediaFormat;Landroid/view/Surface;Landroid/media/MediaCrypto;I)V", false],
                    [0x22d818, 0x22d830, "getName", "()Ljava/lang/String;", false],
                    [0x22d818, 0x22d838, "start", "()V", false],
                    [0x22d818, 0x22d840, "getInputBuffer", "(I)Ljava/nio/ByteBuffer;", false],
                    [0x22d818, 0x22d848, "getOutputImage", "(I)Landroid/media/Image;", false],
                    [0x22d818, 0x22d860, "dequeueInputBuffer", "(J)I", false],
                    [0x22d818, 0x22d868, "queueInputBuffer", "(IIIJI)V", false],
                    [0x22d818, 0x22d870, "dequeueOutputBuffer", "(Landroid/media/MediaCodec$BufferInfo;J)I", false],
                    [0x22d818, 0x22d878, "releaseOutputBuffer", "(IZ)V", false],
                    [0x22d818, 0x22d850, "getOutputFormat", "()Landroid/media/MediaFormat;", false],
                    [0x22d818, 0x22d858, "getCodecInfo", "()Landroid/media/MediaCodecInfo;", false],
                    [0x22d818, 0x22d880, "stop", "()V", false],
                    [0x22d818, 0x22d888, "release", "()V", false],
                    [0x22d890, 0x22d898, "createVideoFormat", "(Ljava/lang/String;II)Landroid/media/MediaFormat;", true],
                    [0x22d890, 0x22d8a0, "getInteger", "(Ljava/lang/String;)I", false],
                    [0x22d890, 0x22d8a8, "setInteger", "(Ljava/lang/String;I)V", false],
                    [0x22d8b0, 0x22d8b8, "<init>", "()V", false],
                    [0x22d8d0, 0x22d8d8, "getCapabilitiesForType", "(Ljava/lang/String;)Landroid/media/MediaCodecInfo$CodecCapabilities;", false],
                    [0x22d8e0, 0x22d8e8, "getVideoCapabilities", "()Landroid/media/MediaCodecInfo$VideoCapabilities;", false],
                    [0x22d8f0, 0x22d8f8, "getSupportedWidths", "()Landroid/util/Range;", false],
                    [0x22d8f0, 0x22d900, "getSupportedHeights", "()Landroid/util/Range;", false],
                    [0x22d8f0, 0x22d908, "getSupportedFrameRatesFor", "(II)Landroid/util/Range;", false],
                    [0x22d8f0, 0x22d910, "isSizeSupported", "(II)Z", false],
                    [0x22d8f0, 0x22d918, "areSizeAndRateSupported", "(IID)Z", false],
                    [0x22d920, 0x22d928, "getLower", "()Ljava/lang/Comparable;", false],
                    [0x22d920, 0x22d930, "getUpper", "()Ljava/lang/Comparable;", false],
                    [0x22d938, 0x22d940, "intValue", "()I", false],
                    [0x22d948, 0x22d950, "doubleValue", "()D", false],
                    [0x22d958, 0x22d960, "isRecoverable", "()Z", false],
                    [0x22d958, 0x22d968, "isTransient", "()Z", false],
                    [0x22d958, 0x22d970, "getDiagnosticInfo", "()Ljava/lang/String;", false],
                    [0x22d978, 0x22d980, "getPlanes", "()[Landroid/media/Image$Plane;", false],
                    [0x22d988, 0x22d990, "getBuffer", "()Ljava/nio/ByteBuffer;", false],
                    [0x22d988, 0x22d9a0, "getRowStride", "()I", false],
                    [0x22d988, 0x22d998, "getPixelStride", "()I", false],
                ];
                for (var mIdx = 0; mIdx < methodSpecs.length; mIdx++) {
                    var spec = methodSpecs[mIdx];
                    var mid = spec[4]
                        ? env.getStaticMethodId(clsRefs[spec[0]], spec[2], spec[3])
                        : env.getMethodId(clsRefs[spec[0]], spec[2], spec[3]);
                    criBase.add(spec[1]).writePointer(mid);
                }
                criBase.add(0x22d8c8).writePointer(env.getFieldId(clsRefs[0x22d8b0], "size", "I"));
                criBase.add(0x22d8c0).writePointer(env.getFieldId(clsRefs[0x22d8b0], "offset", "I"));
                initRefCntPtr.writeS32(1);
            }
            console.log("[+] [AuthBridge] CriMana H264 buffer output enabled: base=" + criBase +
                        " bufFlag=" + criBase.add(0x22cdc4).readS32() +
                        " codecs=" + countPtr.readU16() +
                        " prev=[" + prevSlots.join(",") + "]" +
                        " replaced=" + replaced +
                        " iface=0x" + h264Iface.sub(criBase).toString(16) +
                        " jniRef=" + initRefCntPtr.readS32() +
                        " mediaCodecCls=" + criBase.add(0x22d818).readPointer());
        } catch (e) {
            console.log("[-] [AuthBridge] enableCriManaH264BufferOutput error: " + e);
        }
    }
    enableCriManaH264BufferOutput();

    try {
        var methods = SDKEventHandler.class.getDeclaredMethods();
        for (var i = 0; i < methods.length; i++) {
            console.log("[+] [SDKEventHandler_Method] " + methods[i].getName());
        }
    } catch (e) {}

    // Initialize immediately
    setupAuthState();
    console.log("[+] [AuthBridge] All hooks active and ready.");
    if (!signInCompleted) {
        try {
            console.log("[*] [AuthBridge] Dispatching sign-in for a session attached after SDK initialization.");
            sendSignInComplete();
            signInCompleted = true;
        } catch (e) {
            console.log("[-] [AuthBridge] Immediate sign-in dispatch failed: " + e);
        }
    }
});
