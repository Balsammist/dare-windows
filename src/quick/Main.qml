import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Shapes
import QtQuick.Dialogs as Dialogs

ApplicationWindow {
    id: app
    visible: false
    onClosing: function(event) {
        if (Qt.platform.os !== "windows") return
        event.accepted=false
        backend.closeWindow()
    }
    width: 1064; height: 742
    minimumWidth: 600; minimumHeight: 480
    title: "Dare"
    color: "#111318"
    font.family: "Roboto"
    property Item inlineControl:null
    property bool welcoming:firstRun
    property double warpClock:Date.now()
    readonly property int warpWait:Math.max(0,Math.ceil((cfg.registrationAfter*1000-warpClock)/60000))
    readonly property string warpDelay:"Cloudflare уже выдал конфигурацию. Следующая регистрация через "+warpWait+" мин. Проверка и импорт доступны сейчас."
    Timer {
        running:app.warpWait>0
        interval:1000;repeat:true
        onTriggered:app.warpClock=Date.now()
    }
    onCfgChanged:warpClock=Date.now()
    readonly property bool hasTor:modules.rows.some(r=>r.key==="tor" && r.ready)
    readonly property bool hasPlayer:modules.rows.some(r=>r.key==="player" && r.ready)
    Component {
        id:welcomePage
        Item {
            id:tour
            property int step:0
            readonly property bool viaTor:app.cfg.tor && app.hasTor
            readonly property bool torReady:viaTor && !!app.net.torMs
            readonly property bool skipping:step===2 && !app.hasPlayer && !modules.activeKey
            readonly property bool canAdvance:step===3 ? torReady : step===1 ? profileReady && app.cfg.warp : true
            function withoutRoute(key){
                if(app.cfg[key])backend.option(key,false)
                if(!app.cfg[key])next()
            }
            readonly property bool usable:app.cfg.tor || (app.cfg.warp && profileReady)
            onProfileReadyChanged:if(profileReady && app.cfg.warp && step===1)backend.connectSetup()
            function enableRoute(key,checked){
                if(app.cfg[key]!==checked)backend.option(key,checked)
                if(checked && app.cfg[key])backend.connectSetup()
            }
            component Brand: Item {
                property int size:96
                implicitWidth:size;implicitHeight:size
                Image {anchors.fill:parent;source:"../dare.svg";sourceSize.width:parent.size;sourceSize.height:parent.size}
                Repeater {
                    model:["cloud","onion"]
                    Image {
                        required property int index
                        required property string modelData
                        anchors.fill:parent;source:"../"+modelData+".svg";sourceSize.width:parent.size;sourceSize.height:parent.size
                        opacity:tour.step===(index===0?1:3)?1:0
                        Behavior on opacity {enabled:!app.reduceMotion;NumberAnimation {duration:240;easing.type:Easing.OutCubic}}
                    }
                }
            }
            readonly property bool wide:width>=900
            readonly property bool profileReady:app.cfg.profiles.some(Boolean)
            readonly property var steps:[0,3,1,2,4]
            readonly property color accent:step===1?"#ffbf91":step===3?"#d5bcff":step===4?app.mint:app.primary
            function next(){
                if(step===4){
                    if(modules.finishSetup()){app.welcoming=false;app.navigate(0)}
                }else step=steps[steps.indexOf(step)+1]
            }
            onStepChanged:introScroll.contentItem.contentY=0
            Rectangle {
                id:art;visible:tour.wide;width:visible?Math.round(parent.width*.34):0
                anchors {top:parent.top;bottom:parent.bottom;left:parent.left;margins:16}
                color:"#192334";radius:30;clip:true
                Repeater {
                    model:4
                    Rectangle {
                        required property int index
                        width:art.width*(.48+index*.32);height:width;radius:width/2
                        anchors.centerIn:parent;color:"transparent"
                        border.width:1;border.color:tour.accent;opacity:.36-index*.068
                    }
                }
                Repeater {
                    model:3
                    Rectangle {
                        required property int index
                        width:index===tour.step%3?18:10;height:width;radius:width/2
                        color:tour.accent
                        x:parent.width/2-width/2+parent.width*(.24+.16*index)*Math.cos([-.7,2.45,1.02][index])
                        y:parent.height/2-height/2+parent.width*(.24+.16*index)*Math.sin([-.7,2.45,1.02][index])
                    }
                }
                Brand {anchors.centerIn:parent}
                Txt {text:"Dare";font.pixelSize:25;font.weight:600;anchors {top:parent.top;left:parent.left;margins:28}}
                Txt {text:"Первая настройка";color:app.subtle;anchors {bottom:parent.bottom;left:parent.left;margins:28}}
            }
            Item {
                anchors {left:art.right;right:parent.right;top:parent.top;bottom:parent.bottom;rightMargin:16}
                ColumnLayout {
                    id:panel;spacing:16;width:Math.min(610,parent.width-40);anchors.horizontalCenter:parent.horizontalCenter
                    anchors {top:parent.top;bottom:parent.bottom;topMargin:24;bottomMargin:24}
                    RowLayout {
                        Brand {visible:!tour.wide;size:32}
                        Txt {text:["Знакомство","WARP","Модули","Tor","Готово"][tour.step];color:tour.accent;font.pixelSize:16;font.weight:600}
                        Item {Layout.fillWidth:true}
                        Repeater {
                            model:tour.steps
                            Rectangle {
                                required property int modelData
                                implicitWidth:modelData===tour.step?32:10;implicitHeight:8;radius:4
                                color:tour.steps.indexOf(modelData)<=tour.steps.indexOf(tour.step)?tour.accent:app.outline
                            }
                        }
                    }
                    NamedScroll {
                        id:introScroll;Layout.fillHeight:true;Layout.fillWidth:true;clip:true
                        scrollLabel:"Первая настройка";contentWidth:availableWidth
                        contentHeight:Math.max(availableHeight,body.implicitHeight+12)
                        ColumnLayout {
                            id:body;spacing:15;width:introScroll.availableWidth-8
                            y:Math.max(4,(introScroll.availableHeight-height)/2)
                            Heading {
                                text:["Добро пожаловать в Dare","Настроим WARP","Дополнительные модули","Настроим Tor","Всё готово"][tour.step]
                                font.pixelSize:app.height<560?26:32;font.weight:600
                            }
                            Note {
                                font.pixelSize:16
                                text:["Dare помогает открывать сайты и подключать приложения через WARP или Tor. Можно использовать оба способа вместе.",
                                      "Создайте профиль или откройте готовый файл. Dare проверит соединение и сразу подключит WARP.",
                                      "Модули можно установить и позже в настройках.",
                                      "Начните с автоматического режима. Если подключиться не удастся, выберите другой способ или добавьте мосты.",
                                      "Проверьте свой выбор. Позже всё можно изменить в настройках."][tour.step]
                            }
                            Card {
                                visible:tour.step===0
                                Heading {text:"Сначала — Tor"}
                                Note {text:"Dare подключится к Tor и проверит соединение. Через него можно получить профиль WARP, даже если Cloudflare недоступен напрямую."}
                                Line {}
                                Heading {text:"Затем — WARP и модули"}
                                Note {text:"Создайте профиль WARP или откройте готовый файл. В конце можно добавить проверку YouTube. Любой шаг можно пропустить."}
                            }
                            Card {
                                visible:tour.step===1
                                Heading {text:tour.profileReady?"Профиль готов":"Профиль WARP"}
                                Note {visible:!tour.profileReady;text:"При создании Dare зарегистрирует устройство в Cloudflare и проверит соединение. Закрытый ключ останется на компьютере."}
                                Note {visible:!!text;text:app.cfg.profileMessage || app.cfg.registrationIssue;color:app.primary}
                                Note {
                                    visible:!tour.profileReady && !app.cfg.profileBusy && !app.warpWait
                                    text:tour.viaTor?(tour.torReady?"Запрос пойдёт через Tor. Если связь прервётся, Dare не перейдёт на прямое подключение.":"Ждём подключения Tor. "+app.net.tor+" Чтобы изменить параметры, нажмите «Назад»."):app.cfg.registrationIssue?"Если Cloudflare недоступен напрямую, вернитесь на предыдущий шаг и подключитесь к Tor.":"Dare обратится к Cloudflare напрямую."
                                }
                                Note {visible:!tour.profileReady && app.warpWait>0;text:app.warpDelay}
                                ActionButton {visible:tour.viaTor && !app.net.running && !tour.profileReady;text:"Подключить Tor";onClicked:backend.connectSetup()}
                                Flow {
                                    visible:!tour.profileReady;enabled:!app.cfg.profileBusy;Layout.fillWidth:true;spacing:8
                                    ActionButton {
                                        objectName:"createFirst";kind:"filled"
                                        enabled:!app.warpWait && (!tour.viaTor || tour.torReady)
                                        text:tour.viaTor?"Создать новый через Tor":"Создать новый профиль"
                                        onClicked:{registration.torRetry=tour.viaTor;registration.slot=0;present(registration)}
                                    }
                                    ActionButton {objectName:"importFirst";text:"Импорт .conf или JSON";onClicked:{profileFile.slot=0;present(profileFile)}}
                                    ActionButton {
                                        visible:app.cfg.candidate
                                        text:app.cfg.activating?"Завершить активацию":"Проверить полученный профиль"
                                        onClicked:backend.retryProfile(0,tour.viaTor)
                                    }
                                    ActionButton {text:"Вставить wg://";onClicked:backend.pasteProfile(0)}
                                    ActionButton {visible:app.cfg.draft.slot===0 && !app.cfg.candidate;text:"Проверить черновик";onClicked:backend.useDraft(0,false)}
                                    ActionButton {visible:app.cfg.draft.slot===0 && app.cfg.draft.tcp;text:"Сохранить для TCP…";onClicked:present(tcpOffer)}
                                }
                                Note {visible:tour.profileReady && app.cfg.warp;text:app.net.warpMs?"WARP подключён · "+app.net.warpMs:app.net.warp;color:app.net.warpMs?app.mint:app.primary}
                                ActionButton {
                                    visible:tour.profileReady;objectName:"checkFirstWarp"
                                    readonly property bool running:app.net.running && app.cfg.warp
                                    text:!running?"Подключиться":app.net.checking?"Проверяем…":"Проверить соединение"
                                    kind:running?"tonal":"filled";enabled:!app.net.checking && !app.cfg.profileBusy
                                    onClicked:if(running)backend.check();else tour.enableRoute("warp",true)
                                }
                            }
                            ActionButton {Layout.alignment:Qt.AlignRight;objectName:"skipWarp";visible:tour.step===1;kind:"text";text:"Продолжить без WARP";enabled:!app.cfg.profileBusy;onClicked:tour.withoutRoute("warp")}
                            Toggle {objectName:"builtInTor";visible:tour.step===2 && app.hasTor;enabled:false;checked:true;text:"Tor";hint:"Встроен в Dare. Подключение можно изменить на вкладке Tor."}
                            Note {visible:tour.step===2 && !app.hasPlayer;text:app.online?"Модуль проверки YouTube загрузится через Dare.":app.net.running?"Дождитесь подключения Dare или выберите ZIP.":"Можно скачать модуль проверки YouTube напрямую или выбрать ZIP."}
                            ModuleCard {moduleKey:"player";visible:tour.step===2 && !app.hasPlayer}
                            Note {visible:tour.step===2 && app.hasPlayer;color:app.mint;text:"Модуль проверки YouTube установлен"}
                            ActionButton {Layout.alignment:Qt.AlignRight;visible:tour.step===2 && !app.hasPlayer;enabled:!modules.activeKey;text:"Установить из ZIP";kind:"text";onClicked:present(offlinePackage)}
                            Dialogs.FileDialog {
                                id:offlinePackage
                                nameFilters:["Модули Dare (*.zip)"]
                                onAccepted:modules.pickPackage(selectedFile)
                            }
                            Card {
                                visible:tour.step===3 && app.hasTor
                                Tile {text:"Способ подключения";detail:app.cfg.transport;onClicked:present(modes)}
                                Tile {text:"Добавить свои мосты";detail:"Текст, файл или QR-код";onClicked:{editBridges.adding=true;present(editBridges)}}
                                Note {visible:app.net.running && tour.viaTor;text:tour.torReady?"Tor подключён · "+app.net.torMs:app.net.tor;color:tour.torReady?app.mint:app.primary}
                                ActionButton {
                                    objectName:"firstTor"
                                    readonly property bool running:app.net.running && tour.viaTor && app.net.phase!=="stopping"
                                    text:!running?"Подключиться":app.net.checking?"Проверяем…":"Проверить соединение"
                                    kind:running?"tonal":"filled";enabled:!app.net.checking
                                    onClicked:if(running)backend.check();else tour.enableRoute("tor",true)
                                }
                            }
                            ActionButton {Layout.alignment:Qt.AlignRight;objectName:"skipTor";visible:tour.step===3;kind:"text";text:"Продолжить без Tor";onClicked:tour.withoutRoute("tor")}
                            Note {visible:tour.step===3 && !app.hasTor;text:"Файлы Tor не найдены. Распакуйте Dare заново или повторите установку."}
                            Card {
                                visible:tour.step===4
                                Repeater {
                                    model:[["Tor",!app.hasTor?"Не установлен":app.cfg.tor?"Включён":"Выключен"],["WARP",!app.cfg.warp?"Выключен":tour.profileReady?"Включён":"Нет профиля"],["Проверка YouTube",app.hasPlayer?"Установлена":modules.activeKey==="player"?"Устанавливается":"Не установлена"]]
                                    delegate:RowLayout {
                                        required property var modelData
                                        Heading {text:modelData[0];font.pixelSize:16}
                                        Txt {text:modelData[1];color:app.subtle}
                                    }
                                }
                            }
                            Note {visible:tour.step===4;text:app.online?"Dare подключён.":app.net.running?"Dare подключается. За процессом можно следить на главной.":tour.usable?"Соединение не установлено. Проверьте состояние на главной.":"Когда будете готовы, добавьте профиль WARP или включите Tor."}
                        }
                    }
                    RowLayout {
                        Layout.fillWidth:true;spacing:12
                        ActionButton {objectName:"setupBack";visible:tour.step>0;text:"Назад";kind:"text";enabled:!app.cfg.profileBusy && !modules.activeKey;onClicked:tour.step=tour.steps[tour.steps.indexOf(tour.step)-1]}
                        Item {Layout.fillWidth:true}
                        ActionButton {visible:tour.step===0;text:"Настроить позже";kind:"text";onClicked:if(modules.finishSetup())app.welcoming=false}
                        ActionButton {
                            objectName:"setupNext";visible:tour.canAdvance;kind:tour.skipping?"tonal":"filled";enabled:!app.cfg.profileBusy && modules.activeKey!=="tor"
                            text:tour.step===0?"Начать":tour.step===4?"Открыть Dare":tour.skipping?"Пропустить":"Далее"
                            onClicked:tour.next()
                        }
                    }
                }
            }
        }
    }

    property int page: 0
    Connections {target:modules; function onRequired(){if(!app.welcoming)app.navigate(1)}}
    property bool reduceMotion: backend.reduceMotion()
    onActiveChanged: if (active) {
        reduceMotion=backend.reduceMotion()
        backend.syncLogin()
    }
    property int probePathIndex: 0
    property int probeServiceIndex: 0
    readonly property var probeServices: ["Все","Telegram","Discord","OpenAI","YouTube"]
    readonly property var portNames: ["Общий порт","Только Tor","Только WARP"]
    function portRequirement(index) {
        if (index===1 && !cfg.tor) return "Для этого порта включите Tor."
        if (index===2) {
            if (!cfg.profiles[0] && !cfg.profiles[1]) return "Добавьте профиль WARP."
            if (!cfg.warp) return "Для этого порта включите WARP."
        }
        return ""
    }
    property bool expanded: width >= 960
    readonly property int pad: width >= 840 ? 24 : 16
    readonly property color primary: "#aec7ff"
    readonly property color inkPrimary: "#102e60"
    readonly property color secondaryContainer: "#394760"
    readonly property color inkSecondary: "#d9e3ff"
    readonly property color tonalButton: "#91a5c9"
    readonly property color inkTonalButton: "#11233f"
    readonly property color surface: "#111318"
    readonly property color container: "#1d2027"
    readonly property color high: "#282a32"
    readonly property color ink: "#e2e2eb"
    readonly property color subtle: "#c4c6d0"
    readonly property color outline: "#444751"
    readonly property color mint: "#94d5c6"
    readonly property color warning: "#ffb4ab"
    readonly property string versionLabel:"0.7.0-beta.10"
    readonly property var historyColors:[mint,"#ffa063","#c599fa",outline]
    readonly property var historyLabels:["Доступно","Сбой","Выключено","Нет данных"]
    readonly property var titles: ["Главная","Tor","WARP","Маршруты","Диагностика","Настройки"]
    readonly property var glyphs: ["\ue88a","torproject","cloudflare","\ueacd","\ueaa2","\ue8b8"]
    readonly property var cfg: backend.config
    readonly property var net: backend.network
    readonly property bool online: net.phase==="online"
    readonly property bool busy: net.phase==="starting" || net.phase==="recovering"
    readonly property int columnWidth: Math.min(1120,main.width-pad*2)
    function toast(msg) {
        if (portsDialog.visible && portsDialog.submitting) { portsDialog.message=msg; return }
        snackText.text=msg; snack.open(); hideSnack.restart()
    }
    function openUpdates(){
        if(app.page!==5)app.navigate(5)
        Qt.callLater(function(){if(app.page===5 && active.item)active.item.showUpdates()})
    }
    function navigate(i) { app.page=i; scroll.contentItem.contentY=0 }
    onPageChanged: scroll.contentItem.contentY=0
    onActiveFocusItemChanged: {
        const item=activeFocusItem
        if (!item || !scroll || !active || !item.activeFocusOnTab) return
        let root=item
        while (root && root!==active) root=root.parent
        if (!root) return
        const view=scroll.contentItem
        const y=item.mapToItem(view.contentItem,0,0).y
        if (y<view.contentY || y+item.height>view.contentY+view.height)
            view.contentY=Math.max(0,Math.min(y-12,view.contentHeight-view.height))
    }
    function historySettings() {
        navigate(5)
        active.item.showHistory()
    }
    function inspectHost(host) {
        app.navigate(3)
        active.item.search=host
    }
    function copy(s) { backend.copy(s);toast("Скопировано") }
    Connections {
        target: backend
        function onScanned(lines) {bridgeInput.value+=(bridgeInput.value?"\n":"")+lines}
        function onNotice(message) { app.toast(message) }
    }
    component Txt: Text {
        color: app.ink
        font.family: "Roboto"
        font.pixelSize: 14
        lineHeightMode: Text.FixedHeight
        lineHeight: font.pixelSize>=28 ? 36 : font.pixelSize>=22 ? 28 : font.pixelSize>=16 ? 24 : font.pixelSize>=14 ? 20 : 16
        verticalAlignment: Text.AlignVCenter
        textFormat: Text.PlainText
        elide: Text.ElideRight
        renderType: Text.QtRendering
    }
    component Sym: Text {
        color: app.primary
        font.family: "Material Symbols Rounded"
        font.pixelSize: 24
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        Accessible.ignored: true
    }
    component ChannelIcon: Item {
        id:channel
        property string symbol
        property color tint
        readonly property bool brand:symbol==="torproject" || symbol==="cloudflare"
        implicitHeight:24
        implicitWidth:24
        Sym {anchors.centerIn:parent;text:channel.brand?"":channel.symbol;color:channel.tint}
        Loader {
            anchors.centerIn:parent
            width:24;height:24
            active:channel.brand
            sourceComponent:Component {
                Shape {
                    Accessible.ignored:true
                    ShapePath {
                        strokeColor:channel.tint
                        strokeWidth:1.8
                        fillColor:"transparent"
                        capStyle:ShapePath.RoundCap
                        joinStyle:ShapePath.RoundJoin
                        PathSvg {
                            path:channel.symbol==="torproject"
                                ? "M10 3 Q12 4 12 6 Q12 3.5 15 2 M12 6 C10 9 4.5 10 4.5 15 A7.5 6.5 0 0 0 19.5 15 C19.5 10 14 9 12 6 Z M12 11 C8.5 14 8.5 18 12 21"
                                : "M8 18 H6 A4 4 0 0 1 5.9 10 A6.2 6.2 0 0 1 18 10.5 A3.75 3.75 0 0 1 18 18 H12 M8 14.5 H15"
                        }
                    }
                }
            }
        }
    }
    component Launcher: AbstractButton {
        id:launcher
        // Track the actual opener, including repeated rows and nested sheets.
        property var openedDialog:null
        readonly property bool dialogVisible:!!openedDialog && openedDialog.visible
        Connections {
            target:launcher.openedDialog
            function onVisibleChanged() {
                if(!target.visible)launcher.openedDialog=null
            }
        }
        function present(target) {
            openedDialog=target
            target.open()
        }
    }
    component ActionButton: Launcher {
        id: b
        property string symbol: ""
        property bool selectable:false
        property bool selected:false
        property bool engaged:false
        readonly property bool activeShape:selected || dialogVisible || engaged
        property string kind:selected?"filled":"tonal"
        readonly property bool showFocus:visualFocus && backend.keyboardFocus
        Accessible.checkable:selectable
        Accessible.checked:selected
        property int symbolSize:solo?24:18
        property bool solo: !text
        property string hint: ""
        property color fg: !enabled?app.subtle:kind==="filled"?app.inkPrimary:kind==="tonal" || activeShape?app.inkTonalButton:app.primary
        property color bg: !enabled && kind!=="text"?app.outline:kind==="filled"?app.primary:kind==="tonal" || activeShape?app.tonalButton:"transparent"
        implicitHeight: 48
        implicitWidth: solo ? 48 : Math.max(64,inner.implicitWidth+(kind==="text"?24:36))
        hoverEnabled: true
        opacity: enabled ? 1 : .66
        focusPolicy: Qt.StrongFocus
        Accessible.name: text && hint && text!==hint ? text+", "+hint : text || hint
        Keys.onReturnPressed:click()
        Keys.onEnterPressed:click()
        ToolTip.visible: hovered && hint.length>0
        ToolTip.text: hint
        ToolTip.delay: 550
        background: Rectangle {
            implicitHeight: 40; color: b.bg
            radius: b.down?8:b.activeShape?12:height/2
            border.width: b.showFocus?2:0
            border.color: b.fg
            Behavior on radius { enabled:!app.reduceMotion; NumberAnimation {duration: 120} }
            Rectangle {anchors.fill:parent;radius:parent.radius;color:b.fg;opacity:b.down||b.showFocus?.1:b.hovered?.08:0}
        }
        topInset: 4;bottomInset: 4;leftInset: solo?4:0;rightInset: solo?4:0
        contentItem: Item {
            Row {
                id:inner;anchors.centerIn:parent;spacing:8
                Sym {visible:!!b.symbol;text:b.symbol;color:b.fg;font.pixelSize:b.symbolSize;height:24}
                Txt {visible:!!b.text;text:b.text;color:b.fg;font.weight:500;height:24}
            }
        }
    }
    component CardBody: ColumnLayout {}
    component Card: Rectangle {
        color: app.container; radius:20
        implicitHeight: body.implicitHeight+32
        Layout.fillWidth:true
        property alias gap:body.spacing
        default property alias widgets: body.data
        CardBody {
            id:body
            anchors {top:parent.top;left:parent.left;right:parent.right;margins:16}
            spacing:8
        }
    }
    component Heading: Txt {
        font.pixelSize:18;font.weight:600;Layout.fillWidth:true
        wrapMode:Text.Wrap;elide:Text.ElideNone
    }
    component Note: Txt {color:app.subtle;wrapMode:Text.Wrap;elide:Text.ElideNone;Layout.fillWidth:true}
    component SpeedPlot: Canvas {
        id:plot
        property var dataSet:app.net.samples
        Layout.fillWidth:true;implicitHeight:86
        onDataSetChanged:requestPaint()
        onPaint:{
            const c=getContext("2d"); c.reset()
            c.lineWidth=1;c.strokeStyle=app.outline
            for(let i=0;i<=3;i++){c.beginPath();c.moveTo(0,1+i*(height-2)/3);c.lineTo(width,1+i*(height-2)/3);c.stroke()}
            const values=dataSet
            if(values.length<2)return
            let max=1024
            for(const v of values)max=Math.max(max,v[1]||0,v[2]||0)
            for(let k=1;k<=2;k++){
                c.strokeStyle=k===1?app.primary:app.mint;c.lineWidth=2
                c.beginPath()
                for(let j=0;j<values.length;j++){
                    let pos=width*(1-(values.length-1-j)/59)
                    let level=height-3-(height-6)*(values[j][k]||0)/max
                    if(!j)c.moveTo(pos,level);else c.lineTo(pos,level)
                }
                c.stroke()
            }
        }
        Rectangle {
            visible:plot.dataSet.length<2;anchors.centerIn:parent
            width:emptyText.width+20;height:30;color:app.container
            Txt {id:emptyText;anchors.centerIn:parent;text:"Пока нет данных";color:app.subtle;font.pixelSize:12}
        }
    }
    component Field: TextField {
        id:field
        property string error: ""
        Accessible.description:error
        Layout.fillWidth:true
        implicitHeight:56
        leftPadding:16;rightPadding:16
        font.family:"Roboto";font.pixelSize:16
        color:app.ink;placeholderTextColor:app.subtle;selectionColor:app.secondaryContainer
        selectByMouse:true
        Accessible.name:placeholderText
        background: Rectangle {
            color:field.activeFocus?app.surface:"transparent";radius:12
            border.color:field.error?app.warning:field.activeFocus?app.primary:field.hovered?app.ink:"#8e909b"
            border.width:field.activeFocus?2:1
        }
    }
    component Choice: ComboBox {
        id:choice
        implicitHeight:48
        implicitWidth:144
        leftPadding:14;rightPadding:36
        hoverEnabled:true
        opacity:enabled?1:.55
        background:Rectangle {
            radius:12;color:choice.down?app.secondaryContainer:app.high
            border.width:choice.visualFocus && backend.keyboardFocus?2:1
            border.color:choice.visualFocus && backend.keyboardFocus?app.primary:choice.hovered?app.subtle:app.outline
        }
        indicator:Sym {
            x:choice.width-width-10;anchors.verticalCenter:parent.verticalCenter
            text:choice.popup.visible?"\ue5ce":"\ue5cf"
        }
        contentItem:Txt {text:choice.displayText}
        delegate:ItemDelegate {
            required property int index
            required property var modelData
            width:choice.popup.availableWidth-(choices.contentHeight>choices.height?16:0);height:48
            highlighted:index===choice.highlightedIndex
            contentItem:Txt {text:modelData;color:index===choice.currentIndex?app.primary:app.ink}
            background:Rectangle {radius:10;color:parent.highlighted?app.secondaryContainer:app.high}
        }
        popup:Popup {
            y:choice.height+4;width:choice.width
            padding:4;implicitHeight:choices.contentHeight+8
            margins:8
            background:Rectangle {color:app.high;radius:14;border.color:app.outline}
            contentItem:ListView {
                id:choices;clip:true;implicitHeight:contentHeight
                model:choice.popup.visible?choice.delegateModel:null
                currentIndex:choice.highlightedIndex
                ScrollBar.vertical:PersistentBar {Accessible.name:"Прокрутка вариантов"}
            }
        }
    }
    component Line: Rectangle {Layout.fillWidth:true;implicitHeight:1;color:app.outline}
    component RowState: Rectangle {
        required property var control
        property bool engaged:false
        radius:control.down?8:engaged?12:16
        color:engaged?app.secondaryContainer:control.down?"#263e526f":control.hovered?"#15e2e2eb":"transparent"
        border.width:control.visualFocus && backend.keyboardFocus?2:0;border.color:app.primary
    }
    component Tile: Launcher {
        id:tile
        property bool engaged:false
        property string detail: ""
        property string symbol: ""
        property string endSymbol: "\ue5cc"
        property color tint: app.primary
        property string trailing: ""
        Layout.fillWidth:true
        horizontalPadding:16;verticalPadding:10
        Layout.leftMargin:parent instanceof CardBody?-horizontalPadding:0
        Layout.rightMargin:Layout.leftMargin
        implicitHeight:Math.max(detail?68:52,tileLabels.implicitHeight+verticalPadding*2)
        focusPolicy:Qt.StrongFocus
        Keys.onReturnPressed:click()
        Keys.onEnterPressed:click()
        hoverEnabled:true
        Accessible.name:[text,detail,trailing].filter(s=>s.length).join(", ")
        background: RowState {control:tile;engaged:tile.dialogVisible || tile.engaged}
        contentItem:RowLayout {
            spacing:12
            ChannelIcon {visible:!!tile.symbol;symbol:tile.symbol;tint:tile.tint;Layout.preferredWidth:24}
            ColumnLayout {
                id:tileLabels;spacing:0;Layout.fillWidth:true
                Txt {text:tile.text;font.pixelSize:16;Layout.fillWidth:true}
                Txt {visible:!!tile.detail;text:tile.detail;color:app.subtle;Layout.fillWidth:true;wrapMode:Text.Wrap;elide:Text.ElideNone}
            }
            Txt {visible:!!tile.trailing;text:tile.trailing;color:tile.tint;font.weight:500}
            Sym {visible:!!tile.endSymbol;text:tile.endSymbol;color:app.subtle}
        }
    }
    component Toggle: Switch {
        id:sw
        property string hint:""
        Layout.fillWidth:true
        horizontalPadding:16;verticalPadding:10
        Layout.leftMargin:parent instanceof CardBody?-horizontalPadding:0
        Layout.rightMargin:Layout.leftMargin
        implicitHeight:Math.max(52,switchLabels.implicitHeight+verticalPadding*2)
        focusPolicy:Qt.StrongFocus
        background:RowState {control:sw}
        opacity:enabled?1:.38
        hoverEnabled:true
        Accessible.name:text+(hint?", "+hint:"")
        contentItem:Item {
            Column {
                anchors.verticalCenter:parent.verticalCenter
                id:switchLabels
                Txt {text:sw.text;font.pixelSize:16;width:Math.max(0,sw.availableWidth-sw.indicator.width-12);wrapMode:Text.Wrap;elide:Text.ElideNone}
                Txt {visible:!!sw.hint;text:sw.hint;color:app.subtle;width:Math.max(0,sw.availableWidth-sw.indicator.width-12);wrapMode:Text.Wrap;elide:Text.ElideNone}
            }
        }
        indicator:Rectangle {
            x:sw.width-sw.rightPadding-width;y:(sw.height-height)/2
            width:52;height:32;radius:16
            color:sw.checked?app.primary:app.outline
            border.width:sw.checked?0:2;border.color:"#8e909b"
            Rectangle {
                x:(sw.checked?36:16)-width/2;anchors.verticalCenter:parent.verticalCenter
                color:sw.checked?app.inkPrimary:app.subtle
                width:sw.down?28:sw.checked?24:16;height:width;radius:width/2
                Behavior on x {enabled:!app.reduceMotion;NumberAnimation {duration:140;easing.type:Easing.OutCubic}}
            }
        }
    }
    Rectangle {
        id:rail
        visible:!app.welcoming
        width:app.welcoming?0:app.expanded?240:96
        color:"#181b22"
        anchors {left:parent.left;top:parent.top;bottom:parent.bottom}
        Row {
            height:88;anchors.horizontalCenter:parent.horizontalCenter;spacing:12
            Image {source:"../dare.svg";sourceSize.width:36;sourceSize.height:36;anchors.verticalCenter:parent.verticalCenter}
            Txt {visible:app.expanded;text:"Dare";font.pixelSize:26;font.weight:500;anchors.verticalCenter:parent.verticalCenter}
        }
        Column {
            anchors {top:parent.top;topMargin:app.height<530?74:96;left:parent.left;right:parent.right}
            spacing:4
            Repeater {
                model:app.titles
                delegate:AbstractButton {
                    id:dest
                    required property int index
                    required property string modelData
                    readonly property bool chosen:app.page===index
                    width:rail.width;height:app.expanded?56:app.height<530?58:60
                    hoverEnabled:true
                    Accessible.name:modelData;Accessible.role:Accessible.PageTab;Accessible.selected:chosen
                    focusPolicy:Qt.StrongFocus
                    Keys.onReturnPressed:click()
                    onClicked:app.navigate(index)
                    background:Item {
                        Rectangle {
                            anchors.horizontalCenter:parent.horizontalCenter
                            y:app.expanded?0:2
                            width:app.expanded?parent.width-24:56;height:app.expanded?56:32;radius:height/2
                            color:dest.chosen?app.secondaryContainer:"transparent"
                            border.width:dest.visualFocus && backend.keyboardFocus?2:0;border.color:app.primary
                            Rectangle {anchors.fill:parent;radius:parent.radius;color:app.ink;opacity:dest.down||(dest.visualFocus && backend.keyboardFocus)?.1:dest.hovered?.08:0}
                        }
                        ChannelIcon {symbol:app.glyphs[dest.index];x:app.expanded?28:(parent.width-width)/2;y:app.expanded?16:6;height:24;tint:dest.chosen?app.inkSecondary:app.subtle}
                        Txt {
                            x:app.expanded?68:0;width:parent.width-x
                            height:app.expanded?56:20;y:app.expanded?0:36
                            horizontalAlignment:app.expanded?Text.AlignLeft:Text.AlignHCenter
                            text:dest.modelData;color:dest.chosen?app.inkSecondary:app.subtle
                            font.pixelSize:app.expanded?14:12;font.weight:dest.chosen?600:500
                        }
                    }
                }
            }
        }
        AbstractButton {
            id:versionButton;objectName:"versionButton"
            readonly property string available:updater.state.version
            anchors.horizontalCenter:parent.horizontalCenter;anchors.bottom:parent.bottom
            anchors.bottomMargin:app.height<530?4:16
            width:parent.width-12;height:40;hoverEnabled:true
            text:available?"↑ "+available:app.versionLabel
            Accessible.name:available?"Доступна версия "+available:"Обновления Dare "+app.versionLabel
            background:Rectangle {radius:20;color:versionButton.available?app.primary:versionButton.hovered?app.secondaryContainer:app.container;border.color:versionButton.visualFocus?app.primary:"transparent"}
            contentItem:Txt {text:versionButton.text;color:versionButton.available?app.inkPrimary:app.subtle;font.pixelSize:app.expanded?14:12;minimumPixelSize:9;fontSizeMode:Text.HorizontalFit;horizontalAlignment:Text.AlignHCenter;verticalAlignment:Text.AlignVCenter}
            onClicked:app.openUpdates()
        }

    }
    Item {
        id:main
        anchors {left:rail.right;top:parent.top;right:parent.right;bottom:parent.bottom}
        RowLayout {
            id:bar
            anchors {top:parent.top;horizontalCenter:parent.horizontalCenter}
            visible:!app.welcoming;height:visible?76:0;width:app.columnWidth
            Txt {text:app.titles[app.page];font.pixelSize:28;font.weight:600;Layout.fillWidth:true}
            ActionButton {
                visible:app.page===1 || app.page===4;enabled:app.hasTor;opacity:enabled?1:.35
                text:app.page===1?"Журнал Tor":"";hint:"Журнал Tor";symbol:"\ueb8e"
                kind:app.page===1?"tonal":"text";onClicked:present(logDialog)
            }
            ActionButton {
                visible:app.page===0
                objectName:"portsShortcut";text:"Порты";symbol:"\ue8be";onClicked:present(portsDialog)
            }
        }
        Rectangle {
            id:transfer;objectName:"transferBar"
            property bool inlineVisible:false
            property string label:""
            property bool held:false
            readonly property bool showing:modules.activeKey!=="" && !inlineVisible
            property real progress:showing?1:0
            Behavior on progress {
                enabled:!app.reduceMotion
                NumberAnimation {
                    duration:transfer.showing?300:180
                    easing.type:Easing.BezierSpline
                    easing.bezierCurve:transfer.showing?[.05,.7,.1,1,1,1]:[.3,0,.8,.15,1,1]
                }
            }
            visible:progress>0;enabled:showing;opacity:progress;clip:true
            function sync(){
                if(!modules.activeKey){inlineVisible=false;return}
                label=modules.progressText;held=modules.onHold
                const control=app.inlineControl
                if(!control || !control.visible){inlineVisible=false;return}
                for(let p=control.parent;p;p=p.parent){
                    if(!p.clip)continue
                    const y=control.mapToItem(p,0,0).y
                    if(y+control.height*.5<0 || y+control.height*.5>p.height){inlineVisible=false;return}
                }
                inlineVisible=true
            }
            Connections {target:modules;function onChanged(){Qt.callLater(transfer.sync)}}
            Timer {interval:80;running:!!modules.activeKey;repeat:true;onTriggered:transfer.sync()}
            anchors {top:bar.bottom;horizontalCenter:parent.horizontalCenter}
            width:app.columnWidth;height:56*progress
            radius:18;color:app.high
            RowLayout {
                anchors {left:parent.left;right:parent.right;bottom:parent.bottom;leftMargin:8;rightMargin:12} height:56
                spacing:10
                AbstractButton {
                    id:holdButton;objectName:"holdDownload"
                    Layout.preferredWidth:40;Layout.preferredHeight:40
                    hoverEnabled:true
                    text:transfer.held?"Продолжить":"Приостановить"
                    Accessible.name:text+" · "+modules.progressText
                    ToolTip.visible:hovered;ToolTip.text:text
                    onClicked:modules.stop()
                    background:Rectangle {
                        radius:20;color:holdButton.hovered?app.primary:app.tonalButton
                        border.width:holdButton.visualFocus?2:0;border.color:app.ink
                    }
                    contentItem:Item {
                        Row {
                            anchors.centerIn:parent;spacing:4;visible:!transfer.held
                            Repeater {model:2; Rectangle {width:4;height:16;radius:1;color:app.inkPrimary}}
                        }
                        Canvas {
                            visible:transfer.held;anchors.centerIn:parent;width:22;height:22
                            onVisibleChanged:if(visible)requestPaint()
                            onPaint:{
                                const p=getContext("2d")
                                p.fillStyle=app.inkPrimary;p.beginPath();p.moveTo(6,3);p.lineTo(19,11);p.lineTo(6,19);p.closePath();p.fill()
                            }
                        }
                    }
                }
                Txt {text:transfer.label;Layout.fillWidth:true;font.pixelSize:14;elide:Text.ElideRight}
                ActionButton {text:"Отменить";kind:"text";onClicked:modules.cancelDownload()}
                ActionButton {visible:!app.welcoming;kind:"text";text:"Модули";onClicked:{app.navigate(5); Qt.callLater(function(){if(app.page===5 && active.item)active.item.showModules()})}}
            }
        }
        Loader {
            active:app.welcoming;visible:active
            anchors {top:transfer.bottom;left:parent.left;right:parent.right;bottom:parent.bottom}
            sourceComponent:welcomePage
        }
        NamedScroll {
            id:scroll;visible:!app.welcoming
            scrollLabel:app.titles[app.page]
            anchors {left:parent.left;right:parent.right;top:transfer.bottom;topMargin:transfer.progress*8;bottom:parent.bottom}
            contentWidth:availableWidth
            contentHeight:active.height>height?active.height+24:active.height
            ScrollBar.horizontal.policy:ScrollBar.AlwaysOff
            Loader {
                id:active
                onLoaded:if(app.page===5 && !app.reduceMotion)enterSettings.restart()
                NumberAnimation {id:enterSettings;target:active;property:"opacity";from:0;to:1;duration:140}
                active:!app.welcoming
                width:app.columnWidth;x:(main.width-width)/2
                sourceComponent:[dashboard,torPage,warpPage,routesPage,diagnostics,preferences][app.page]
            }
        }
    }
    Popup {
        id:snack
        x:(app.width-width)/2;y:app.height-height-22
        z:100; focus:false; padding:16;width:Math.min(480,app.width-48)
        background:Rectangle{color:"#e2e2eb";radius:4}
        contentItem:Txt{id:snackText;color:"#282a32";wrapMode:Text.Wrap;elide:Text.ElideNone}
        Timer {id:hideSnack;interval:4100;onTriggered:snack.close()}
    }
    Component {
        id:dashboard
        ColumnLayout {
            spacing:8
            Card {
                color:app.online?"#192e30":"#202735"
                GridLayout {
                    Layout.fillWidth:true
                    columns:app.columnWidth>=540?2:1
                    columnSpacing:16;rowSpacing:6
                    ColumnLayout {
                        Layout.fillWidth:true;spacing:4
                        RowLayout {
                            spacing:9
                            Rectangle {
                                width:10;height:10;radius:5
                                color:app.online?app.mint:app.net.phase==="error"?app.warning:app.busy?app.primary:app.subtle
                            }
                            Heading {text:app.net.heading;font.pixelSize:24}
                        }
                        Note {text:app.net.detail}
                    }
                    ActionButton {
                        objectName:"connect"
                        selectable:true;selected:app.net.running
                        kind:"filled";text:app.net.running?"Отключиться":"Подключиться"
                        symbol:"\ue8ac";enabled:app.net.phase!=="stopping"
                        onClicked:backend.toggle()
                    }
                }
                Line {
                    Rectangle {
                        visible:app.busy
                        width:parent.width*app.net.percent/100;height:3;radius:2;color:app.mint
                    }
                }
                Tile {
                    text:"127.0.0.1:"+app.cfg.port
                    symbol:"\ue8be";trailing:"HTTP и SOCKS5"
                    objectName:"mainProxy";endSymbol:"\ue88e";implicitHeight:48
                    Accessible.name:"Как использовать прокси "+text
                    onClicked:app.explainPort(0)
                }
                RowLayout {
                    visible:!!app.net.tunnel.state
                    Layout.fillWidth:true
                    ColumnLayout {
                        spacing:2
                        Heading { text:"Системный TUN";font.pixelSize:16 }
                        Note {
                            text:app.net.tunnel.detail || ""
                            color:app.net.tunnel.state==="active"?app.mint:app.net.tunnel.state==="error"?app.warning:app.subtle
                        }
                    }
                    ActionButton {
                        objectName:"tunButton"
                        engaged:!!app.net.tunnel.busy
                        enabled:app.net.tunnel.state!=="stopping" && (!!app.net.tunnel.available || !!app.net.tunnel.busy)
                        text:app.net.tunnel.state==="starting"?"Отменить":app.net.tunnel.busy?"Выключить TUN":"Включить TUN"
                        onClicked:if(app.net.tunnel.busy)backend.toggleTun();else present(tunDialog)
                    }
                }
            }
            GridLayout {
                Layout.fillWidth:true
                columns:app.columnWidth>=646?2:1
                rowSpacing:8;columnSpacing:8
                Card {
                    Layout.preferredWidth:1;Layout.fillHeight:true
                    Heading {text:"Трафик"}
                    RowLayout {
                        Layout.fillWidth:true;spacing:14
                        Repeater {
                            model:["Получено","Отправлено"]
                            delegate:ColumnLayout {
                                required property int index
                                required property string modelData
                                Layout.fillWidth:true;spacing:4
                                Row {
                                    spacing:4
                                    Sym {text:index===0?"\ue5db":"\ue5d8";color:index===0?app.primary:app.mint;font.pixelSize:18}
                                    Txt {text:modelData;font.pixelSize:12;color:app.subtle}
                                }
                                Txt {text:app.net.rates[index];font.pixelSize:22}
                            }
                        }
                    }
                    SpeedPlot {}
                    Txt {text:"Последние 60 секунд";color:app.subtle;font.pixelSize:12}
                }
                Card {
                    Layout.preferredWidth:1;Layout.fillHeight:true
                    Heading {text:"Каналы связи"}
                    Tile {text:"Tor";symbol:"torproject";detail:app.net.tor;trailing:app.net.torMs;onClicked:app.navigate(1)}
                    Line {}
                    Tile {text:"WARP";symbol:"cloudflare";detail:app.net.warp;tint:app.mint;trailing:app.net.warpMs;onClicked:app.navigate(2)}
                }
            }
            Card {
                Tile {text:"Маршрутизация";detail:app.cfg.summary;symbol:"\ueacd";onClicked:app.navigate(3)}
            }
        }
    }
    Component {
        id:torPage
        ColumnLayout {
            id:torView
            ModuleCard {moduleKey:"tor"}
            spacing:12
            readonly property var rows:app.cfg.bridges
            readonly property var enabledRows:rows.filter(b=>b.active)
            readonly property var measured:enabledRows.filter(b=>b.passed && b.latency!=null)
            readonly property int best:measured.length?Math.min(...measured.map(b=>b.latency)):0
            readonly property var ping:app.net.pingInfo
            readonly property bool running:!!app.net.batch
            property bool options:false
            function matches(b){
                return !bridgeFilter.visible || (b.title+" "+b.state+" "+b.detail).toLowerCase().includes(bridgeFilter.text.trim().toLowerCase())
            }
            ColumnLayout {
                objectName:"torControls";Layout.fillWidth:true;spacing:12
                enabled:app.hasTor;opacity:enabled?1:.34
            Card {
                color:"#202735"
                Toggle {
                    objectName:"torSwitch"
                    text:"Использовать Tor"
                    hint:app.net.tor+(app.net.torMs?"  ·  "+app.net.torMs:"")
                    checked:app.cfg.tor
                    onClicked:backend.option("tor",checked)
                }
                Line {}
                Tile {text:"Способ подключения";symbol:"\ue9f4";detail:app.cfg.transport;onClicked:present(modes)}
                Tile {text:"Страны выхода";symbol:"\ue894";detail:app.cfg.countries;onClicked:present(countryDialog)}
            }
            Card {
                gap:14
                RowLayout {
                    Heading {text:"Мосты";font.pixelSize:22}
                    ActionButton {
                        objectName:"addBridges";symbol:"\ue145";kind:"filled";text:"Добавить мосты"
                        engaged:editBridges.visible && editBridges.adding
                        onClicked:present(addBridges)
                    }
                }
                Note {
                    visible:!torView.rows.length
                    text:"Если Tor не подключается, запросите мосты у Tor Project или добавьте свои."
                }
                Note {
                    visible:app.net.fetching || !!app.net.source
                    text:app.net.fetching?"Запрашиваем мосты у Tor Project…":app.net.source
                    color:app.primary
                }
                RowLayout {
                    Layout.fillWidth:true
                    visible:torView.rows.length>0
                    ColumnLayout {
                        spacing:2
                        Heading {text:"Включено "+torView.enabledRows.length+" из "+torView.rows.length;font.pixelSize:16}
                        Note {text:torView.measured.length?"Лучшее время HTTPS · "+torView.best+" мс":"Нет успешных замеров"}
                    }
                    ActionButton {
                        objectName:"checkBridges";symbol:torView.running?"\ue5cd":"\ue640"
                        engaged:torView.running
                        text:torView.running?"Отменить":"Пинг всех"
                        enabled:torView.running?!torView.ping.stopping:!!torView.enabledRows.length
                        onClicked:backend.ping()
                    }
                }
                ColumnLayout {
                    visible:!!torView.ping.status && !!torView.rows.length
                    Layout.fillWidth:true;spacing:6
                    Note {objectName:"bridgeStatus";text:torView.ping.status;color:app.primary}
                    ProgressBar {
                        id:batchProgress;objectName:"bridgeProgress"
                        visible:torView.running
                        Layout.fillWidth:true;Accessible.name:"Проверено мостов"
                        to:Math.max(1,torView.ping.total);value:torView.ping.done
                        background:Rectangle {implicitHeight:6;radius:3;color:app.secondaryContainer}
                        contentItem:Item {
                            implicitHeight:6
                            Rectangle {width:parent.width*batchProgress.visualPosition;height:6;radius:3;color:app.primary}
                            Rectangle {anchors.right:parent.right;y:1;width:4;height:4;radius:2;color:app.primary}
                        }
                    }
                }
                RowLayout {
                    visible:torView.rows.length>0
                    Field {id:bridgeFilter;visible:torView.rows.length>1;placeholderText:"Найти мост";implicitHeight:48}
                    ActionButton {text:"Изменить список";kind:"text";onClicked:present(editBridges)}
                }
                Note {visible:bridgeFilter.visible && !torView.rows.some(b=>torView.matches(b));text:"Мосты не найдены"}
                Repeater {
                    model:torView.rows
                    delegate:ColumnLayout {
                        id:bridgeRow
                        required property var modelData
                        required property int index
                        readonly property bool testing:torView.ping.key===modelData.identity
                        readonly property string title:modelData.transport+"  ·  № "+(index+1)
                        visible:torView.matches(modelData)
                        Layout.fillWidth:true;spacing:8
                        Line {Layout.bottomMargin:4}
                        Toggle {
                            objectName:"bridgeSwitch"+bridgeRow.index
                            text:bridgeRow.title
                            checked:bridgeRow.modelData.active
                            hint:bridgeRow.modelData.origin
                            onClicked:backend.bridge(bridgeRow.modelData.identity,checked)
                        }
                        RowLayout {
                            spacing:8;Layout.fillWidth:true
                            Rectangle {
                                Layout.fillWidth:true;implicitHeight:48;radius:14
                                color:bridgeRow.testing?app.secondaryContainer:app.surface
                                RowLayout {
                                    anchors.fill:parent;anchors.leftMargin:12;anchors.rightMargin:12
                                    Item {
                                        implicitWidth:24;implicitHeight:24
                                        Sym {
                                            anchors.centerIn:parent
                                            visible:!bridgeRow.testing
                                            text:bridgeRow.modelData.passed?"\ue5ca":bridgeRow.modelData.measured?"\ue5cd":"\ue640"
                                            color:latency.color
                                            font.pixelSize:bridgeRow.modelData.measured && !bridgeRow.modelData.passed?16:24
                                        }
                                        Rectangle {
                                            anchors.centerIn:parent
                                            visible:bridgeRow.testing || (bridgeRow.modelData.measured && !bridgeRow.modelData.passed)
                                            width:20;height:20;radius:10;color:"transparent"
                                            border.width:2;border.color:latency.color
                                            Item {
                                                anchors.fill:parent;visible:bridgeRow.testing
                                                Rectangle {x:9;y:4;width:2;height:7;radius:1;color:latency.color}
                                                Rectangle {x:9;y:9;width:6;height:2;radius:1;color:latency.color}
                                            }
                                        }
                                    }
                                    Txt {
                                        id:latency;objectName:"bridgeLatency"+bridgeRow.index
                                        Layout.fillWidth:true;font.weight:500
                                        text:bridgeRow.testing?(torView.ping.stopping?"Отмена…":"Проверяем HTTPS…"):bridgeRow.modelData.state
                                        color:bridgeRow.testing?app.inkSecondary:bridgeRow.modelData.passed?app.mint:bridgeRow.modelData.measured?app.warning:app.subtle
                                    }
                                }
                            }
                            ActionButton {
                                objectName:"pingBridge"+bridgeRow.index
                                engaged:bridgeRow.testing
                                text:bridgeRow.testing?"Отмена":"Пинг"
                                hint:bridgeRow.title
                                enabled:bridgeRow.testing?!torView.ping.stopping:!torView.running
                                onClicked:{
                                    if(bridgeRow.testing)backend.ping()
                                    else if(bridgeRow.modelData.active)backend.pingBridge(bridgeRow.modelData.identity,false)
                                    else {checkOff.key=bridgeRow.modelData.identity;present(checkOff)}
                                }
                            }
                            ActionButton {
                                kind:"text";symbol:"\ue872";hint:"Удалить мост "+(bridgeRow.index+1)
                                enabled:!bridgeRow.testing
                                onClicked:{
                                    bridgeInput.value=backend.withoutBridge(bridgeRow.modelData.identity)
                                    removeBridges.amount=1
                                    present(removeBridges)
                                }
                            }
                        }
                        Note {visible:!!text && !bridgeRow.testing;Layout.leftMargin:12;Layout.rightMargin:12;Layout.bottomMargin:6;text:bridgeRow.modelData.detail}
                    }
                }
            }
            Card {
                Tile {
                    objectName:"bridgeOptions";text:"Настройки мостов";symbol:"\ue8b8"
                    detail:"В наборе до "+app.cfg.pool_size+" · Фоновая проверка "+(app.cfg.background?"включена":"выключена")
                    endSymbol:torView.options?"\ue5ce":"\ue5cf"
                    onClicked:torView.options=!torView.options
                }
                RowLayout {
                    visible:torView.options
                    Heading {text:"Мостов в наборе";font.pixelSize:16}
                    Repeater {
                        model:4
                        delegate:ActionButton {
                            required property int index
                            selectable:true;selected:app.cfg.pool_size===index+1
                            implicitWidth:48
                            text:String(index+1);hint:"Мостов в наборе"
                            onClicked:if(!selected)backend.pool(index+1)
                        }
                    }
                }
                Toggle {visible:torView.options;text:"Проверять мосты в фоне";hint:"При сбоях Dare меняет частоту проверок";checked:app.cfg.background;onClicked:backend.option("background",checked)}
            }
            RowLayout {
                ActionButton {text:"Сбросить настройки Tor";kind:"text";symbol:"\uf053";onClicked:present(resetDialog)}
                ActionButton {text:"Отменить";kind:"text";enabled:app.cfg.undo;onClicked:backend.undo()}
            }
        }
    }
    }
    Sheet {
        id:addBridges
        ColumnLayout {
            anchors.fill:parent;spacing:10
            RowLayout {
                Heading {text:"Добавить мосты";font.pixelSize:22}
                ActionButton {symbol:"\ue5cd";kind:"text";hint:"Закрыть";onClicked:addBridges.close()}
            }
            Tile {
                objectName:"manualBridges";text:"Добавить свои";detail:"Текст, файл, QR-код или камера";symbol:"\ue2c7"
                onClicked:{addBridges.close();editBridges.adding=true;present(editBridges)}
            }
            Line {}
            Heading {text:"Запросить у Tor Project"}
            Note {text:"Страна запроса не меняет страну выхода. Если внешний прокси не нужен, оставьте порт пустым."}
            GridLayout {
                columns:3;columnSpacing:12
                Note {text:"Код страны"}
                Note {text:"Порт SOCKS5"}
                Note {text:"Транспорт"}
                Field {id:requestCountry;placeholderText:"Код страны";text:app.cfg.country;maximumLength:2}
                Field {id:upstream;Accessible.name:"Порт SOCKS5";placeholderText:"Необязательно";text:app.cfg.upstream;maximumLength:5}
                Choice {id:sourceType;implicitHeight:56;Accessible.name:"Транспорт";Layout.fillWidth:true;displayText:currentIndex===0?"Авто":currentText;model:["auto","webtunnel","obfs4"];currentIndex:model.indexOf(app.cfg.requestTransport)}
            }
            RowLayout {
                Item {Layout.fillWidth:true}
                ActionButton {text:"Сохранить параметры";kind:"text";onClicked:if(backend.bridgeSource(requestCountry.text,sourceType.currentText,upstream.text))addBridges.close()}
                ActionButton {text:app.net.fetching?"Запрашиваем…":"Получить мосты";kind:"filled";enabled:!app.net.fetching;onClicked:{
                    if(backend.bridgeSource(requestCountry.text,sourceType.currentText,upstream.text)){addBridges.close();backend.fetchBridges()}
                }}
            }
        }
    }
    Sheet {
        id:tcpOffer
        ColumnLayout {
            anchors.fill:parent;spacing:12
            Heading {text:"Сохранить профиль для TCP?"}
            Note {text:"Dare ещё раз проверит HTTPS. Если WARP подтверждён, черновик заменит "+(app.cfg.draft.slot===0?"основной":"запасной")+" профиль."}
            Note {text:"Для UDP нужен работающий выход WARP. До подтверждения Dare выберет доступный резерв или заблокирует UDP. Голосовые вызовы могут не работать."}
            RowLayout {
                ActionButton {text:"Отмена";onClicked:tcpOffer.close()}
                ActionButton {text:"Проверить и сохранить";kind:"filled";onClicked:{tcpOffer.close();backend.useDraft(app.cfg.draft.slot,true)}}
            }
        }
    }
    Component {
        id:warpPage
        ColumnLayout {
            spacing:8
            Card {
                Toggle {text:"Использовать WARP";hint:app.net.warp;checked:app.cfg.warp;onClicked:backend.option("warp",checked)}
                Note {text:"Каждому устройству нужен свой ключ. Перед сохранением Dare проверит HTTPS и UDP."}
                Note {visible:!!app.cfg.profileMessage;text:app.cfg.profileMessage;color:app.primary}
                Note {visible:app.warpWait>0;text:app.warpDelay}
                ActionButton {id:warpDetails;property bool expanded:false;visible:!!app.cfg.warpReport;kind:"text";text:expanded?"Скрыть подробности":"Последняя проверка профиля";onClicked:expanded=!expanded}
                Note {visible:warpDetails.expanded;text:app.cfg.warpReport}
                Note {visible:app.cfg.candidate;text:app.cfg.activating?
                    "Cloudflare зарегистрировал устройство. Завершите активацию без нового ключа.":
                    "Есть непроверенный профиль. Выберите, куда сохранить его после успешной проверки."}
            }
            Repeater {
                model:["Основной профиль","Запасной профиль"]
                delegate:Card {
                    required property string modelData
                    required property int index
                    RowLayout {
                        Heading {text:modelData;Layout.fillWidth:false}
                        ActionButton {
                            objectName:"editWarp"+index
                            engaged:warpEditor.visible && warpEditor.slot===index
                            visible:app.cfg.profiles[index];enabled:!app.cfg.profileBusy
                            kind:"text";symbol:"\ue3c9";symbolSize:18
                            hint:"Изменить параметры WARP · "+modelData
                            onClicked:warpEditor.begin(index,modelData)
                        }
                        Item {Layout.fillWidth:true}
                    }
                    Note {
                        text:app.cfg.profiles[index]?"Профиль добавлен":index===0?
                            "Загрузите конфигурацию или зарегистрируйте устройство.":
                            "Dare перейдёт на этот профиль, если основной перестанет отвечать."
                    }
                    Note {visible:app.cfg.profiles[index] && !!text;text:app.net.udpState[index]}
                    Note {visible:app.cfg.draft.slot===index;text:app.cfg.draft.tcp?"В черновике подтверждён HTTPS. STUN не ответил.":"Черновик сохранён. Проверка HTTPS не прошла."}
                    Flow {
                        Layout.fillWidth:true;spacing:8
                        enabled:!app.cfg.profileBusy
                        ActionButton {visible:app.cfg.draft.slot===index;text:"Проверить черновик";onClicked:backend.useDraft(index,false)}
                        ActionButton {visible:app.cfg.draft.slot===index && app.cfg.draft.tcp;text:"Сохранить для TCP…";onClicked:present(tcpOffer)}
                        ActionButton {
                            objectName:"newWarp"+index;hint:modelData;enabled:!app.warpWait
                            text:"Создать новый профиль";kind:app.cfg.profiles[index]?"tonal":"filled"
                            onClicked:{registration.slot=index;registration.torRetry=false;present(registration)}
                        }
                        ActionButton {hint:modelData;text:"Импорт .conf или JSON";onClicked:{profileFile.slot=index;present(profileFile)}}
                        ActionButton {
                            objectName:"retryWarp"+index;hint:modelData;visible:app.cfg.candidate
                            text:app.cfg.activating?"Завершить активацию":"Проверить полученный профиль"
                            onClicked:backend.retryProfile(index,app.cfg.tor && !!app.net.torMs)
                        }
                        ActionButton {hint:modelData;visible:app.cfg.profiles[index];text:"Проверить текущий";kind:"filled";onClicked:backend.probe(index)}
                        ActionButton {text:"Вставить wg://";hint:modelData;onClicked:backend.pasteProfile(index)}
                        ActionButton {hint:modelData;visible:app.cfg.profiles[index];text:"Экспорт";onClicked:{exportPrompt.slot=index;present(exportPrompt)}}
                        ActionButton {hint:modelData;visible:app.cfg.profiles[index];text:"Удалить";kind:"text";onClicked:{removeProfile.slot=index;present(removeProfile)}}
                    }
                }
            }
        }
    }
    Sheet {
        id:warpEditor
        property int slot:0
        property string title
        property bool textMode:false
        property string error:""
        closePolicy:app.cfg.profileBusy?Popup.NoAutoClose:Popup.CloseOnEscape
        function begin(index, label) {
            slot=index
            title=label
            error=""
            textMode=false
            warpFields.model=backend.profileFields(index)
            warpScroll.contentItem.contentY=0
            if(warpFields.count)open()
        }
        function submit(save=true) {
            if(app.cfg.profileBusy)return
            let values=[]
            for(let i=0;i<warpFields.count;i++)values.push(warpFields.itemAt(i).value)
            const result=backend.profileDraft(slot,values,configText.text,textMode,save)
            error=result.error || ""
            if(error || result.pending)return
            if(result.unchanged){close();return}
            if(textMode){
                warpFields.model=result.fields
                configText.clear()
                warpScroll.contentItem.contentY=0
                textMode=false
            } else {
                configText.text=result.text
                configText.cursorPosition=0
                textMode=true
                configText.forceActiveFocus()
            }
        }
        Connections {
            target:backend
            function onProfileEditFinished(ok,message) {
                if(ok || !warpEditor.visible){warpEditor.close();app.toast(message)}
                else warpEditor.error=message
            }
        }
        onClosed:{configText.clear();warpFields.model=[];backend.cancelProfileEdit()}
        width:Math.min(app.width-48,660)
        height:Math.min(app.height-48,660)
        ColumnLayout {
            anchors.fill:parent;spacing:10
            RowLayout {
                Heading {text:warpEditor.title;font.pixelSize:22}
                ActionButton {
                    objectName:"warpMode"
                    text:warpEditor.textMode?"К полям":"Текст .conf"
                    enabled:!app.cfg.profileBusy
                    onClicked:warpEditor.submit(false)
                }
            }
            Note {
                text:warpEditor.textMode?
                    "Чтобы оставить ключ, сохраните <скрыт> в строке PrivateKey. Новый ключ будет виден при вводе. DNS и AllowedIPs сохраняются для экспорта.":
                    "Endpoint — IP и порт сервера. Все строки профиля доступны в режиме «Текст .conf»."
            }
            NamedScroll {
                scrollLabel:"Конфигурация WARP"
                visible:warpEditor.textMode
                Layout.fillWidth:true;Layout.fillHeight:true
                clip:true
                FormArea {
                    id:configText;objectName:"warpConfig"
                    Accessible.name:"Конфигурация WARP"
                    readOnly:app.cfg.profileBusy
                    selectByMouse:true;wrapMode:TextEdit.Wrap;textFormat:TextEdit.PlainText
                    padding:14;rightPadding:22
                    font.family:"Consolas";font.pixelSize:15
                    color:app.ink;selectionColor:app.secondaryContainer
                    background:Rectangle {
                        color:app.surface;radius:12;border.color:configText.activeFocus?app.primary:app.outline
                    }
                }
            }
            NamedScroll {
                id:warpScroll
                scrollLabel:"Параметры WARP"
                clip:true
                visible:!warpEditor.textMode
                enabled:!app.cfg.profileBusy
                Layout.fillWidth:true;Layout.fillHeight:true
                contentWidth:availableWidth
                ScrollBar.horizontal.policy:ScrollBar.AlwaysOff
                ColumnLayout {
                    id:warpForm
                    width:warpScroll.availableWidth-20
                    spacing:8
                    Repeater {
                        id:warpFields
                        delegate:RowLayout {
                            required property var modelData
                            property alias value:input.text
                            Layout.fillWidth:true
                            Txt {text:modelData.label;Layout.preferredWidth:158}
                            Field {
                                id:input
                                objectName:"warpField"+modelData.label
                                implicitHeight:48
                                text:modelData.value;placeholderText:modelData.label
                                onActiveFocusChanged:if(activeFocus){
                                    const view=warpScroll.contentItem
                                    view.contentY=Math.max(0,Math.min(view.contentHeight-view.height,
                                        Math.min(parent.y, Math.max(view.contentY,parent.y+height-view.height))))
                                }
                            }
                        }
                    }
                }
            }
            Note {
                text:app.cfg.profileBusy?"Проверяем HTTPS и UDP…":warpEditor.error || "Dare заменит профиль после проверки HTTPS и UDP."
                color:warpEditor.error?app.warning:app.subtle
            }
            RowLayout {
                Item {Layout.fillWidth:true}
                ActionButton {text:"Отмена";kind:"text";enabled:!app.cfg.profileBusy;onClicked:warpEditor.close()}
                ActionButton {objectName:"saveWarp";text:"Проверить и сохранить";kind:"filled";enabled:!app.cfg.profileBusy;onClicked:warpEditor.submit()}
            }
        }
    }
    Sheet {
        id:registration
        property bool torRetry:false
        onAboutToShow:viaTor.checked=torRetry || (!app.welcoming && app.cfg.tor && app.hasTor && !!app.net.torMs)
        onClosed: torRetry=false
        property int slot:0
        ColumnLayout {
            anchors.fill:parent;spacing:16
            Heading {text:registration.slot===0?"Новый основной профиль":"Новый запасной профиль";font.pixelSize:22}
            Note {text:"Dare создаст новый ключ и зарегистрирует устройство в Cloudflare. Закрытый ключ останется на компьютере."}
            Note {visible:app.cfg.profiles[registration.slot];text:"Текущий профиль заменится только после успешной проверки HTTPS и UDP."}
            Toggle {id:viaTor;objectName:"warpViaTor";visible:app.hasTor && app.cfg.tor;enabled:!registration.torRetry
                text:"Регистрация через Tor";hint:checked?"Без перехода на прямое подключение":"Прямой запрос в Cloudflare"}
            Note {text:viaTor.checked && !app.net.torMs?"Дождитесь подключения Tor.":"Tor используется только для регистрации. Dare проверит WARP отдельно. Следующая регистрация доступна через 5 минут после получения профиля."}
            RowLayout {
                Item {Layout.fillWidth:true}
                ActionButton {text:"Отмена";kind:"text";onClicked:registration.close()}
                ActionButton {objectName:"confirmWarp";text:viaTor.checked?"Создать через Tor":"Создать напрямую";kind:"filled";enabled:!app.warpWait && (!viaTor.checked || !!app.net.torMs)
                    onClicked:{const tor=registration.torRetry || viaTor.checked;registration.close();backend.registerProfile(registration.slot,true,tor)}}
            }
        }
    }
    Sheet {
        id:exportPrompt
        property int slot:0
        ColumnLayout {
            anchors.fill:parent;spacing:16
            Heading {text:"Экспортировать профиль?";font.pixelSize:22}
            Note {text:"Файл .conf будет содержать закрытый ключ без шифрования. Сохраните его в личной папке и не передавайте другим людям."}
            RowLayout {
                Item {Layout.fillWidth:true}
                ActionButton {text:"Отмена";kind:"text";onClicked:exportPrompt.close()}
                ActionButton {text:"Выбрать файл";onClicked:{exportPrompt.close();present(saveProfile)}}
            }
        }
    }
    Dialogs.FileDialog {
        id:saveProfile
        fileMode:Dialogs.FileDialog.SaveFile
        defaultSuffix:"conf"
        nameFilters:["WireGuard (*.conf)"]
        onAccepted:backend.exportProfile(exportPrompt.slot,selectedFile)
    }
    Dialogs.FileDialog {
        id:profileFile
        property int slot
        nameFilters:["WireGuard (*.conf *.json)","Все файлы (*)"]
        onAccepted:backend.importProfile(slot,selectedFile)
    }
    Component {
        id:routesPage
        ColumnLayout {
            property alias search:domain.text
            spacing:8
            Card {
                Heading {text:"Маршрут для домена"}
                Field {id:domain;objectName:"domain";Accessible.name:"Маршрут для домена";placeholderText:"Например, gemini.google.com"}
                ActionButton {visible:!!domain.text;text:"Очистить";kind:"text";onClicked:domain.clear()}
                RowLayout {
                    visible:app.online && !!domain.text
                    ActionButton {text:"Проверить пути";enabled:app.cfg.probes;onClicked:backend.probeDomain(domain.text,false)}
                    ActionButton {text:"Снять исключение";kind:"text";onClicked:backend.probeDomain(domain.text,true)}
                }
                Note {visible:app.online && !!domain.text;text:app.net.probeMessage}
                Note {text:domain.text?backend.explain(domain.text,app.cfg.revision):"Введите домен, чтобы увидеть маршрут без запроса к сайту."}
                Note {visible:!!domain.text;text:"Выберите маршрут, чтобы сохранить правило."}
                RowLayout {
                    visible:!!domain.text
                    Repeater {
                        model:["Tor","WARP","Напрямую","Авто"]
                        delegate:ActionButton {
                            required property string modelData
                            required property int index
                            enabled:!!domain.text
                            selectable:true
                            selected:backend.ruleIndex(domain.text,app.cfg.revision)===index
                            text:modelData
                            onClicked:backend.rule(domain.text,index)
                        }
                    }
                }
            }
            Card {
                id:ruleList
                property int section:0
                property int number:0
                property var result:backend.rulePage(filter.text,section,number,app.cfg.revision)
                property bool expanded:false
                Connections {
                    target:backend
                    function onConfigChanged(){ruleList.number=0}
                }
                Heading {text:"Правила доменов"}
                RowLayout {
                    ActionButton {text:"Импорт списка";kind:"filled";symbol:"\ue14f";onClicked:present(importRules)}
                    ActionButton {text:"Отменить";kind:"text";enabled:app.cfg.undo;onClicked:backend.undo()}
                    Item {Layout.fillWidth:true}
                    ActionButton {symbol:"\uf053";hint:"Сбросить маршруты";kind:"text";onClicked:present(clearRules)}
                }
                Tile {
                    text:"Свои · "+app.cfg.ruleCount+"    Импорт · "+app.cfg.imported
                    detail:ruleList.expanded?"Свернуть список":"Смотреть и редактировать"
                    endSymbol:ruleList.expanded?"\ue5ce":"\ue5cf"
                    onClicked:{ruleList.expanded=!ruleList.expanded;if(ruleList.expanded && !app.cfg.ruleCount && app.cfg.imported)ruleList.section=1}
                }
                ColumnLayout {
                    Layout.fillWidth:true
                    visible:ruleList.expanded
                    RowLayout {
                        Repeater {
                            model:["Свои","Импорт","Встроенные"]
                            delegate:ActionButton {
                                required property int index
                                required property string modelData
                                selectable:true;selected:ruleList.section===index;text:modelData
                                onClicked:{ruleList.number=0;ruleList.section=index}
                            }
                        }
                    }
                    Field {id:filter;placeholderText:"Поиск по домену";onTextChanged:ruleList.number=0}
                    Note {visible:!ruleList.result.count;text:filter.text?"Нет совпадений":"В этой группе пока нет правил"}
                    RowLayout {
                        visible:ruleList.result.count>25
                        ActionButton {symbol:"\ue5c4";hint:"Назад";enabled:ruleList.number>0;onClicked:ruleList.number--}
                        Txt {text:(ruleList.number*25+1)+"–"+Math.min((ruleList.number+1)*25,ruleList.result.count)+" из "+ruleList.result.count;Layout.fillWidth:true;horizontalAlignment:Text.AlignHCenter}
                        ActionButton {symbol:"\ue5c8";hint:"Далее";enabled:(ruleList.number+1)*25<ruleList.result.count;onClicked:ruleList.number++}
                    }
                    Repeater {
                        model:ruleList.expanded?ruleList.result.rows:[]
                        delegate:Tile {
                            required property var modelData
                            text:modelData.key
                            detail:!modelData.active?"Отключено":modelData.group==="builtin"?"Встроенное":modelData.group
                            trailing:modelData.path;endSymbol:"\ue3c9"
                            onClicked:editRoute.selectRule(modelData)
                            engaged:editRoute.visible && editRoute.group===modelData.group && editRoute.original===modelData.key
                        }
                    }
                }
            }
            Card {
                Heading {text:"Правила сервисов"}
                Note {text:"Адреса .onion доступны только через Tor. Если выбранный канал недоступен, Dare заблокирует запрос."}
                Repeater {
                    model:app.cfg.services
                    delegate:Tile {required property var modelData;text:modelData.label;detail:modelData.domain;trailing:modelData.path;onClicked:app.inspectHost(modelData.domain)}
                }
                Line {}
                Tile {text:"Остальные домены";trailing:app.cfg.fallback;onClicked:present(fallbackDialog)}
                Toggle {text:"Напрямую для .ru, .su и .рф";hint:"Сайт увидит ваш обычный IP";checked:app.cfg.zones;onClicked:backend.option("zones",checked)}
            }
        }
    }
    Component {
        id:diagnostics
        ColumnLayout {
            spacing:8
            Timer {
                running:app.visible && app.visibility!==Window.Minimized && !app.net.running
                interval:60000;repeat:true;triggeredOnStart:true
                onTriggered:backend.poll()
            }
            Card {
                color:app.online?"#192e30":"#202735"
                RowLayout {
                    Heading {text:app.net.running?app.net.heading:"Подключение"}
                    ActionButton {
                        text:"Копировать отчёт";symbol:"\ue14d";kind:"text"
                        enabled:app.net.running || !!app.net.taskReport
                        onClicked:app.copy(app.net.report)
                    }
                }
                GridLayout {
                    visible:app.net.running
                    columns:app.columnWidth>=600?2:1
                    columnSpacing:24;rowSpacing:6
                    Repeater {
                        model:app.net.checks.length
                        delegate:RowLayout {
                            required property int index
                            readonly property var modelData:app.net.checks[index] || {label:"",value:""}
                            Layout.fillWidth:true;Layout.preferredWidth:1
                            Sym {text:modelData.ok?"\ue86c":"\ue88e";font.pixelSize:20
                                color:modelData.ok?app.mint:modelData.value==="Нет ответа"?app.warning:app.subtle}
                            Note {text:modelData.label}
                            Txt {text:modelData.value;font.weight:500}
                        }
                    }
                }
                RowLayout {
                    Note {
                        text:app.net.checking?"Ждём результатов…":app.net.running?app.net.checked:
                            "Прокси остановлен. Подключитесь, чтобы проверить каналы и сервисы."
                    }
                    ActionButton {
                        objectName:"quickCheck";kind:app.online?"tonal":"filled"
                        text:app.net.running?"Проверить каналы":"На главную"
                        enabled:!app.net.running || (app.net.phase!=="stopping" && !app.net.checking)
                        onClicked:if(app.net.running)backend.check();else app.navigate(0)
                    }
                }
            }
            ModuleCard {moduleKey:"player"}
            Card {
                id:tests
                readonly property bool unavailable:app.probeServiceIndex===4 && !app.hasPlayer
                readonly property var result:app.net.probe
                readonly property bool running:app.net.task==="diagnostics"
                readonly property bool retry:!!result.state && result.path===app.probePathIndex
                    && result.service===app.probeServices[app.probeServiceIndex]
                Heading {text:"Проверка сервисов"}
                GridLayout {
                    columns:2;columnSpacing:12;rowSpacing:4
                    Note {text:"Маршрут"}
                    Note {text:"Сервис"}
                    Choice {
                        objectName:"probePath";Layout.fillWidth:true;enabled:!tests.running && !tests.unavailable;opacity:tests.unavailable?.34:1
                        model:["Общие правила","Tor","Основной WARP","Резервный WARP"]
                        Accessible.name:"Маршрут проверки"
                        currentIndex:app.probePathIndex
                        onActivated:app.probePathIndex=currentIndex
                    }
                    Choice {
                        objectName:"probeService";Layout.fillWidth:true;enabled:!tests.running
                        model:app.hasPlayer?app.probeServices:["Все","Telegram","Discord","OpenAI","YouTube · нет модуля"]
                        Accessible.name:"Сервис"
                        currentIndex:app.probeServiceIndex
                        onActivated:app.probeServiceIndex=currentIndex
                    }
                }
                Note {
                    visible:!tests.running
                    text:tests.unavailable?"Установите модуль проверки YouTube, чтобы запустить тестовое видео.":[
                        "Dare загрузит медиа Telegram и, если установлен модуль проверки YouTube, запустит тестовое видео.",
                        "Проверим два дата-центра, веб-версию и загрузку медиа. Это расходует трафик.",
                        "Проверим API и Gateway. Через WARP доступна проверка UDP. Звонок не выполняется.",
                        "Проверим сайт ChatGPT, API и WebSocket без входа в аккаунт.",
                        "Dare проверит доступ к YouTube и запустит тестовое видео. Для воспроизведения нужен модуль проверки YouTube."
                    ][app.probeServiceIndex]
                }
                RowLayout {
                    spacing:16
                    ActionButton {
                        objectName:"probeRun";kind:tests.running?"tonal":"filled"
                        text:tests.running?(app.net.cancelling?"Отменяем…":"Отменить проверку"):
                            tests.retry?"Повторить проверку":app.probeServiceIndex===0?"Проверить все сервисы":"Проверить "+app.probeServices[app.probeServiceIndex]
                        enabled:tests.running?!app.net.cancelling:(!tests.unavailable && app.online && !app.net.task);opacity:tests.unavailable?.34:1
                        onClicked:if(tests.running)backend.cancelTask()
                            else backend.diagnose(app.probePathIndex,app.probeServices[app.probeServiceIndex])
                    }
                    Note {
                        visible:!!text
                        text:tests.running?(tests.result.total?"Выполнено "+tests.result.done+" из "+tests.result.total:"Запускаем проверку…"):
                            app.net.task==="qr"?"Завершите сканирование QR-кода.":app.net.running && !app.online?app.net.heading:""
                    }
                }
                ProgressBar {
                    visible:tests.running && tests.result.total>0
                    Accessible.name:"Ход проверки сервисов"
                    Layout.fillWidth:true
                    id:probeProgress
                    to:Math.max(1,tests.result.total);value:tests.result.done
                    background:Rectangle {implicitHeight:6;color:app.secondaryContainer;radius:3}
                    contentItem:Item {
                        implicitHeight:6
                        Rectangle {width:parent.width*probeProgress.visualPosition;height:6;color:app.primary;radius:3}
                    }
                }
                Line {visible:!!tests.result.state}
                Heading {
                    visible:!!tests.result.state
                    text:tests.running?tests.result.title:
                        (tests.result.state==="failed"?"Проверка прервана":tests.result.state==="cancelled"?"Проверка отменена":"Результаты")
                        +"  ·  "+tests.result.title
                    color:tests.result.state==="failed"?app.warning:app.ink
                }
                Note {
                    visible:tests.result.state==="failed"
                    text:"Не удалось завершить все запросы. Проверьте подключение и повторите проверку."
                }
                Note {visible:!!text;text:tests.result.routes}
                Note {
                    objectName:"probeSummary"
                    visible:!!text
                    text:tests.result.summary || ""
                    color:tests.result.outcomes.indexOf("failed")>=0?app.warning:app.ink
                }
                Repeater {
                    model:tests.result.lines.length
                    delegate:RowLayout {
                        required property int index
                        readonly property string line:tests.result.lines[index] || ""
                        readonly property string outcome:tests.result.outcomes[index] || ""
                        readonly property int splitAt:line.indexOf(" · ")
                        Layout.fillWidth:true;spacing:12
                        Sym {
                            text:parent.outcome==="ok"?"\ue86c":parent.outcome==="limited"?"\ue88e":"\ue5cd"
                            color:parent.outcome==="ok"?app.mint:parent.outcome==="limited"?app.subtle:app.warning
                            font.pixelSize:18
                            Accessible.ignored:false
                            Accessible.role:Accessible.StaticText
                            Accessible.name:parent.outcome==="ok"?"Успешно":parent.outcome==="limited"?"Ограничение":"Сбой"
                        }
                        Txt {
                            text:parent.splitAt<0?"":parent.line.slice(0,parent.splitAt)
                            color:app.primary;font.weight:500;Layout.preferredWidth:152
                            wrapMode:Text.Wrap;elide:Text.ElideNone
                        }
                        Note {
                            text:parent.splitAt<0?parent.line:parent.line.slice(parent.splitAt+3)
                            color:parent.outcome==="failed"?app.warning:app.subtle
                        }
                    }
                }
            }
            Card {
                RowLayout {
                    Heading {text:"Доступность за сутки"}
                    Item {Layout.fillWidth:true}
                    ActionButton {
                        objectName:"clearAvailabilityButton"
                        kind:"text";text:"Очистить"
                        hint:"Очистить историю проверок и смены маршрутов"
                        onClicked:present(clearAvailability)
                    }
                }
                Note {text:"Одно деление — 15 минут. Выберите время мышью или стрелками на клавиатуре."}
                Flow {
                    Layout.fillWidth:true;spacing:16
                    Repeater {
                        model:app.historyLabels
                        delegate:Row {
                            required property string modelData
                            required property int index
                            spacing:6
                            Rectangle {width:10;height:10;y:5;radius:3;color:app.historyColors[parent.index]}
                            Txt {text:parent.modelData}
                        }
                    }
                }
                Repeater {
                    model:app.net.timeline.length
                    delegate:ColumnLayout {
                        id:historyRow
                        required property int index
                        readonly property var modelData:app.net.timeline[index]
                        Layout.fillWidth:true
                        Note {
                            objectName:"historyLabel"+historyRow.index
                            text:historyRow.modelData.label+"   ·   "+
                                (bar.inspecting?bar.detail:historyRow.modelData.coverage)
                        }
                        Canvas {
                            id:bar
                            objectName:"historyBar"+historyRow.index
                            readonly property string cells:historyRow.modelData.cells.join("")
                            property int selected:95
                            readonly property bool inspecting:activeFocus || historyHover.hovered
                            readonly property int cell:historyHover.hovered && !keyboard
                                ?atX(historyHover.point.position.x):selected
                            property bool keyboard:false
                            readonly property int endTime:app.net.timelineEnd-(95-cell)*900
                            readonly property string detail:Qt.formatDateTime(new Date((endTime-900)*1000),"dd.MM HH:mm")
                                +"–"+Qt.formatDateTime(new Date(endTime*1000),"HH:mm")
                                +"   ·   "+app.historyLabels[Number(cells[cell])]
                            function atX(x) {return Math.max(0,Math.min(95,Math.floor(96*x/Math.max(1,width))))}
                            function choose(position) {
                                selected=Math.max(0,Math.min(95,position))
                                keyboard=true
                            }
                            Layout.fillWidth:true;implicitHeight:22
                            activeFocusOnTab:true
                            Accessible.role:Accessible.Slider
                            Accessible.name:historyRow.modelData.label
                            Accessible.description:detail
                            Accessible.onIncreaseAction:choose(cell+1)
                            Accessible.onDecreaseAction:choose(cell-1)
                            Keys.onLeftPressed:choose(cell-1)
                            Keys.onRightPressed:choose(cell+1)
                            Keys.onPressed:event=>{
                                if(event.key===Qt.Key_Home || event.key===Qt.Key_End) {
                                    choose(event.key===Qt.Key_Home?0:95)
                                    event.accepted=true
                                }
                            }
                            HoverHandler {
                                id:historyHover
                                onPointChanged:bar.keyboard=false
                            }
                            TapHandler {
                                onTapped:point=>{
                                    bar.selected=bar.atX(point.position.x)
                                    bar.forceActiveFocus(Qt.MouseFocusReason)
                                }
                            }
                            Rectangle {
                                visible:bar.inspecting
                                x:bar.cell*bar.width/96-1
                                y:-2;width:bar.width/96+2;height:bar.height+4
                                color:"transparent";border.color:app.ink;border.width:2;radius:2
                            }
                            onCellsChanged:requestPaint()
                            onPaint:{
                                const ctx=getContext("2d")
                                const palette=app.historyColors
                                ctx.reset()
                                for(let i=0;i<96;i++){
                                    ctx.fillStyle=palette[Number(cells[i])]
                                    ctx.fillRect(i*width/96,0,Math.max(1,width/96-1),height)
                                }
                            }
                        }
                    }
                }
            }
            Card {
                Heading {text:"Трафик"}
                GridLayout {
                    columns:2
                    Repeater {
                        model:["Соединения","Получено","Отправлено","Прокси TCP"]
                        delegate:Note {required property string modelData;required property int index;text:modelData+" · "+app.net.counters[index]}
                    }
                }
                Note {text:"↓ "+app.net.rates[0]+"    ↑ "+app.net.rates[1]}
                SpeedPlot {}
                Tile {text:"Мосты Tor";detail:app.net.tor;onClicked:app.navigate(1)}
                Note {visible:!!app.net.source;text:app.net.source}
            }
            Card {
                objectName:"siteStatus"
                Heading {text:"Доступность сайтов"}
                Note {
                    text:!app.net.running?"Подключитесь, чтобы Dare начал проверять сайты.":
                        !app.net.services.length?"Ждём первых ответов по HTTPS…":
                        "Dare проверяет сайты по HTTPS в фоне. Под названием сайта указан маршрут, который Dare выбрал автоматически."
                }
                RowLayout {
                    visible:app.net.servicePaths.length>0
                    spacing:8
                    Note {text:"Сайт и маршрут";Layout.preferredWidth:142;Layout.fillWidth:false}
                    Repeater {
                        model:app.net.servicePaths.length
                        delegate:Note {
                            required property int index
                            Layout.preferredWidth:1
                            text:app.net.servicePaths[index] || ""
                            horizontalAlignment:Text.AlignHCenter
                        }
                    }
                }
                Repeater {
                    model:app.net.services.length
                    delegate:ColumnLayout {
                        id:siteRow
                        required property int index
                        readonly property var site:app.net.services[index] || {label:"",path:"",cells:[]}
                        Layout.fillWidth:true
                        spacing:8
                        Line {}
                        RowLayout {
                            spacing:8
                            ColumnLayout {
                                spacing:0;Layout.preferredWidth:142;Layout.minimumWidth:142;Layout.maximumWidth:142
                                Txt {text:siteRow.site.label;font.pixelSize:16;font.weight:500}
                                Note {text:siteRow.site.path;font.pixelSize:13}
                            }
                            Repeater {
                                model:siteRow.site.cells.length
                                delegate:Item {
                                    id:cell
                                    required property int index
                                    readonly property var info:siteRow.site.cells[index] || {label:"",path:""}
                                    Layout.fillWidth:true;Layout.preferredWidth:1;implicitHeight:36
                                    Accessible.role:Accessible.StaticText
                                    Accessible.name:siteRow.site.label+", "+info.path+", "+info.label
                                    Rectangle {
                                        anchors.centerIn:parent;radius:10
                                        width:Math.min(parent.width,112);height:30
                                        color:cell.info.ok===true?"#203936":cell.info.ok===false?"#442e32":app.high
                                        Txt {
                                            anchors.centerIn:parent;text:cell.info.label
                                            color:cell.info.ok===true?app.mint:cell.info.ok===false?app.warning:app.subtle
                                            font.weight:500;font.pixelSize:13
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                Note {visible:app.net.services.length>0;text:"Успешный ответ сайта не гарантирует, что видео или звонки работают."}
            }
            Card {
                objectName:"routeChanges"
                Heading {text:"Смена маршрутов за сутки"}
                Note {
                    text:app.net.events.length?"Последние изменения, сначала новые.": "За последние сутки Dare не зафиксировал смены маршрута."
                }
                Repeater {
                    model:app.net.events.length
                    delegate:ColumnLayout {
                        required property int index
                        readonly property var entry:app.net.events[index] || {when:"",groups:"",before:"",after:""}
                        Layout.fillWidth:true;spacing:4
                        Line {visible:parent.index>0}
                        RowLayout {
                            Note {text:parent.parent.entry.groups;color:app.ink;font.weight:500;font.pixelSize:16}
                            Txt {text:parent.parent.entry.when;color:app.subtle;font.pixelSize:13}
                        }
                        RowLayout {
                            spacing:10
                            Txt {text:parent.parent.entry.before;color:app.subtle}
                            Txt {text:"→";color:app.subtle}
                            Txt {text:parent.parent.entry.after;color:parent.parent.entry.blocked?app.warning:app.mint;font.weight:500}
                        }
                    }
                }
                Note {visible:!!app.net.alerts;text:"Сейчас есть потери пакетов UDP. Канал — "+app.net.alerts;color:app.warning}
            }
            Card {Tile {objectName:"journalTile";text:"Журнал Tor";symbol:"\ueb8e";detail:"Этапы подключения, смена мостов и ошибки";onClicked:present(logDialog)}}
            Card {
                objectName:"recentCard"
                RowLayout {
                    Heading {text:"Последние подключения"}
                    ActionButton {
                        objectName:"recentAction"
                        text:app.cfg.history?"Очистить":"Настройки";kind:"text"
                        enabled:!app.cfg.history || !!app.net.recent.length
                        onClicked:{
                            if(app.cfg.history)backend.clearTraffic()
                            else app.historySettings()
                        }
                    }
                }
                Note {
                    visible:!app.cfg.history || !app.net.recent.length
                    text:app.cfg.history?"Пока нет подключений":"История выключена"
                }
                Note {
                    visible:app.cfg.history
                    text:"Нажмите на домен, чтобы открыть его в правилах. Короткие подключения могут не попасть в список. Выбор маршрута не подтверждает ответ сайта."
                }
                Repeater {
                    model:app.cfg.history?app.net.recent.length:0
                    delegate:Tile {
                        required property int index
                        objectName:"recent"+index
                        readonly property var entry:app.net.recent[index]
                        text:entry?entry.host:"";detail:entry?entry.detail:"";trailing:entry?entry.path:""
                        ToolTip.text:text+" · "+detail+" · "+trailing
                        ToolTip.visible:hovered || visualFocus
                        ToolTip.delay:500
                        onClicked:if(entry)app.inspectHost(entry.host)
                    }
                }
            }
        }
    }
    Component {
        id:preferences
        ColumnLayout {
            Component.onCompleted:{backend.syncLogin();backend.syncDiscord()}
            function showUpdates(){ jump(updateCard) }
            function jump(card){
                const view=scroll.contentItem
                const top=card.mapToItem(view.contentItem,0,0).y
                const margin=Math.max(32,Math.min(72,view.height*.1))
                const goal=Math.max(0,Math.min(scroll.contentHeight-scroll.availableHeight,top-margin))
                glide.stop()
                if(app.reduceMotion) view.contentY=goal
                else { glide.to=goal;glide.start() }
                card.forceActiveFocus()
            }
            NumberAnimation {
                id:glide;target:scroll.contentItem;property:"contentY"
                duration:260;easing.type:Easing.OutCubic
            }
            Connections {target:scroll.contentItem;function onMovementStarted(){glide.stop()}}
            function showModules(){ jump(modulesCard) }
            function showHistory() { focusHistory.restart() }
            Timer {
                id:focusHistory
                interval:50
                onTriggered:{
                    privacy.forceActiveFocus()
                    const view=scroll.contentItem
                    const top=privacy.mapToItem(view.contentItem,0,0).y
                    view.contentY=Math.max(0,Math.min(scroll.contentHeight-scroll.height,top-(scroll.height-privacy.height)/2))
                }
            }
            spacing:8
            Card {
                Heading {text:"Запуск и закрытие"}
                Toggle {text:"Показывать значок в трее";checked:app.cfg.tray;onClicked:backend.preference("tray",checked)}
                Toggle {objectName:"loginToggle";text:"Запускать при входе в Windows";hint:app.cfg.loginHint || "";checked:app.cfg.login;onClicked:backend.preference("login",checked)}
                Toggle {text:"Запускать свёрнутым в трей";enabled:app.cfg.login && app.cfg.tray;checked:app.cfg.login && app.cfg.login_hidden && app.cfg.tray;onClicked:backend.preference("login_hidden",checked)}
                Toggle {objectName:"connectOnOpen";text:"Подключаться при входе в программу";hint:"При каждом запуске Dare, в том числе вручную.";checked:app.cfg.login_connect;onClicked:backend.preference("login_connect",checked)}
                Tile {text:"При закрытии окна";detail:app.cfg.close_action==="quit"?"Выходить из Dare":app.cfg.tray?"Сворачивать в трей":"Сворачивать на панель задач";onClicked:{present(closeDialog)}}
            }
            Card {
                RowLayout {
                    Heading {text:"Локальный прокси"}
                    ActionButton {text:"Изменить порты";symbol:"\ue3c9";onClicked:present(portsDialog)}
                }
                Note {text:"Нажмите на адрес для инструкции или на протокол, чтобы скопировать ссылку."}
                Repeater {
                    model:app.portNames
                    delegate:ColumnLayout {
                        id:address
                        required property string modelData
                        required property int index
                        readonly property bool configured:app.cfg.listeners[index]
                        readonly property string host:"127.0.0.1:"+app.cfg.ports[index]
                        Layout.fillWidth:true;spacing:2
                        Line {visible:address.index>0;Layout.bottomMargin:8}
                        Txt {text:address.modelData;font.pixelSize:16;font.weight:500}
                        Note {visible:!address.configured;text:"Выключен"}
                        RowLayout {
                            visible:address.configured
                            Layout.fillWidth:true;spacing:4
                            ActionButton {
                                kind:"text";text:address.host;objectName:"portHelp"+address.index
                                hint:"Как использовать этот порт";onClicked:app.explainPort(address.index)
                            }
                            Item {Layout.fillWidth:true}
                            Repeater {
                                model:["HTTP","SOCKS5"]
                                delegate:ActionButton {
                                    required property string modelData
                                    objectName:"copy"+modelData+address.index
                                    kind:"text";symbol:address.width>=386?"\ue14d":"";text:modelData
                                    hint:"Скопировать "+text+" · "+address.modelData
                                    Accessible.name:hint
                                    onClicked:app.copy(text.toLowerCase()+"://"+address.host)
                                }
                            }
                        }
                        Note {visible:address.configured && !!text;text:app.portRequirement(address.index)}
                    }
                }
            }
            Card {
                visible:app.cfg.discord.bound!==undefined
                Heading {text:"Discord"}
                Note {text:app.cfg.discord.detail || ""}
                Note {text:app.cfg.discord.folder || ""; textFormat:Text.PlainText}
                Dialogs.FolderDialog {
                    id:discordFolder
                    title:"Папка Discord с каталогом app-*"
                    onAccepted:backend.chooseDiscord(selectedFolder)
                }
                ActionButton {
                    visible:!app.cfg.discord.bound
                    text:"Выбрать папку Discord"
                    onClicked:discordFolder.open()
                }
                Note {
                    visible:app.cfg.discord.available===true
                    text:(app.cfg.discord.bound && app.net.discordRoute?"Маршрут по правилам · "+app.net.discordRoute+". ":"")+
                         (app.cfg.discord.voice
                          ? (app.cfg.discord.bound ? "Голос и видео через UDP · "+app.net.discordUdp+"." : "При привязке голос и видео пойдут через WARP.")
                          : "Для передачи голоса через Dare нужны Drover 0.11 и доступный UDP через WARP.")
                }
                RowLayout {
                    ActionButton {
                        objectName:"discordBinding"
                        enabled:!!app.cfg.discord.bound || !!app.cfg.discord.available
                        text:app.cfg.discord.bound?"Отвязать Discord":"Привязать Discord"
                        onClicked:backend.bindDiscord(!app.cfg.discord.bound)
                    }
                    ActionButton {kind:"text";text:"Проверить";onClicked:backend.syncDiscord()}
                }
            }
            Card {
                Heading {text:"Приватность"}
                Toggle {id:privacy;objectName:"historyToggle";text:"История подключений";checked:app.cfg.history;hint:"До 60 записей за 30 минут";onClicked:backend.option("history",checked)}
                Toggle {text:"Проверки доменов";hint:"Разрешить HTTPS-запросы через доступные каналы";checked:app.cfg.probes;onClicked:backend.option("probes",checked)}
                ActionButton {text:"Очистить историю подключений";kind:"text";onClicked:backend.clearTraffic()}
            }
            Card {
                Tile {objectName:"restoreTile";text:"Вернуть рабочие настройки";symbol:"\uf053"
                    detail:"Из сохранённой копии после успешного подключения"
                    onClicked:{
                        const summary=backend.previewRestore()
                        if(summary){restoreDialog.summary=summary;present(restoreDialog)}
                    }
                }
            }
            Card {
                id:modulesCard
                Heading {text:"Модули";objectName:"modulesHeading"}
                Note {text:"Mihomo встроен в Dare и обслуживает все подключения."}
                Toggle {objectName:"settingsBuiltInTor";enabled:false;checked:app.hasTor;text:"Tor";hint:app.hasTor?"Встроен в Dare. Подключение можно изменить на вкладке Tor.":"Файлы Tor повреждены. Повторите установку."}
                Note {text:"Источник — GitHub проекта Dare. Если рядом есть папка Modules, Dare возьмёт пакет из неё."}
                Field {
                    id:moduleUrl
                    placeholderText:"Другой источник HTTPS (необязательно)"
                    Accessible.name:"Адрес каталога пакетов"
                    text:modules.source
                    onEditingFinished:modules.source=text.trim()
                }
                Dialogs.FileDialog {
                    id:moduleFile
                    property string moduleKey
                    nameFilters:["Пакет Dare (*.zip)"]
                    onAccepted:modules.file(moduleKey,selectedFile)
                }
                Repeater {
                    model:modules.rows.filter(row=>row.key!=="tor")
                    delegate:ColumnLayout {
                        required property var modelData
                        Layout.fillWidth:true
                        spacing:4
                        Heading {text:modelData.title;font.pixelSize:16}
                        Note {text:modelData.key==="tor"?"Подключает к сети Tor напрямую или через мосты.":"Проверяет, загружается ли видео на YouTube и начинается ли воспроизведение."}
                        Note {text:modelData.size+(modelData.ready?" · Установлен":modelData.paused?" · Пауза":modelData.message?" · "+modelData.message:"")}
                        RowLayout {
                            visible:!modelData.ready
                            ActionButton {
                                objectName:"module_"+modelData.key
                                property bool tracking:modelData.busy && visible
                                onTrackingChanged:if(tracking)app.inlineControl=this
                                Component.onCompleted:if(tracking)app.inlineControl=this
                                enabled:modelData.enabled || modelData.busy
                                text:modelData.busy?(modelData.paused?"Продолжить":"Пауза"):modelData.message==="Продолжить загрузку"?"Продолжить":modelData.message?"Повторить":"Установить"
                                onClicked:if(modelData.busy)modules.stop();else modules.start(modelData.key,moduleUrl.text.trim())
                            }
                            ActionButton {visible:modelData.busy;text:"Отменить";kind:"text";onClicked:modules.cancelDownload()}
                            ActionButton {
                                kind:"text";visible:!modelData.busy;text:"Выбрать ZIP";enabled:modelData.enabled
                                onClicked:{moduleFile.moduleKey=modelData.key;moduleFile.open()}
                            }
                        }
                    }
                }
            }
            Card {
                id:updateCard
                border.color:activeFocus?app.primary:"transparent"
                readonly property var view:updater.state
                property bool expandedNotes:false
                Heading {text:"О Dare и обновления";objectName:"updatesHeading"}
                Note {text:"Dare "+app.versionLabel+(updateCard.view.commit?" · "+updateCard.view.commit:"")+" · Windows x64"+(updateCard.view.last?"\nПоследняя проверка "+updateCard.view.last:"")}
                Toggle {objectName:"autoUpdates";visible:!updateCard.view.preview;text:"Проверять автоматически";hint:"Каждые 30 минут через GitHub. Установка только с вашего согласия.";checked:updateCard.view.auto;enabled:!updateCard.view.busy;onClicked:updater.option("auto",checked)}
                Toggle {objectName:"previewUpdates";text:"Предварительные версии · dev";hint:"Проверка и установка вручную. Нужна подписанная сборка последнего коммита.";checked:updateCard.view.preview;enabled:!updateCard.view.busy;onClicked:updater.option("preview",checked)}
                Note {visible:!!text;text:updateCard.view.message;textFormat:Text.PlainText;color:app.primary}
                ColumnLayout {
                    visible:!!updateCard.view.version
                    Layout.fillWidth:true
                    Heading {text:"Dare "+updateCard.view.version+"  ·  "+updateCard.view.size;font.pixelSize:17}
                    Note {visible:updateCard.view.player;text:"Вместе с Dare обновится установленный модуль проверки YouTube."}
                    Note {visible:!!text;text:updateCard.view.notes;textFormat:Text.PlainText;maximumLineCount:updateCard.expandedNotes?200:5;elide:Text.ElideRight}
                    ActionButton {visible:updateCard.view.notes.length>180;kind:"text";text:updateCard.expandedNotes?"Свернуть":"Что нового";onClicked:updateCard.expandedNotes=!updateCard.expandedNotes}
                }
                Flow {
                    Layout.fillWidth:true;spacing:8
                    ActionButton {objectName:"checkUpdates";visible:updateCard.view.phase!=="ready";enabled:!updateCard.view.busy;text:updateCard.view.preview?"Проверить dev":"Проверить обновления";onClicked:updater.check(true)}
                    ActionButton {objectName:"downloadUpdate";visible:updateCard.view.phase==="available";text:"Скачать";kind:"filled";onClicked:updater.fetch()}
                    ActionButton {visible:updateCard.view.phase==="loading";text:"Пауза";onClicked:updater.pause()}
                    ActionButton {objectName:"applyUpdate";visible:updateCard.view.phase==="ready";text:"Установить и перезапустить";kind:"filled";onClicked:updater.apply()}
                }
                Note {text:"Для запуска Tor проверьте время Windows и подключение к сети."}
                Note {text:"Dare работает как локальный прокси. При выходе из приложения соединение закроется."}
                ActionButton {objectName:"showWelcome";kind:"text";text:"Открыть первую настройку";onClicked:app.welcoming=true}
            }

        }
    }
    component ModuleCard: Card {
        id:offer
        required property string moduleKey
        readonly property var info:modules.rows.find(row=>row.key===moduleKey)
        readonly property bool tor:moduleKey==="tor"
        readonly property bool narrow:app.columnWidth<520
        readonly property string title:tor?"Tor · не установлен":"Проверка YouTube · нет модуля"
        visible:!!info && !info.ready
        color:tor?"#202b40":"#193032"
        GridLayout {
            columns:offer.narrow?1:2
            columnSpacing:16;rowSpacing:10
            Layout.fillWidth:true
            RowLayout {
                spacing:14; Layout.fillWidth:true
                Rectangle {
                    implicitWidth:44;implicitHeight:44;radius:22
                    color:offer.tor?app.secondaryContainer:"#274849"
                    ChannelIcon {
                        anchors.centerIn:parent;width:24;height:24
                        visible:offer.tor && !offer.info?.busy;symbol:"\ue894";tint:app.primary
                    }
                    Row {
                        anchors.centerIn:parent;spacing:4;visible:!!offer.info?.busy && !offer.info?.paused
                        Repeater {model:2;Rectangle {width:4;height:16;radius:1;color:app.mint}}
                    }
                    AbstractButton {
                        objectName:"hold_"+offer.moduleKey;anchors.fill:parent
                        visible:!!offer.info?.busy;hoverEnabled:true;z:1
                        text:offer.info?.paused?"Продолжить":"Приостановить"
                        Accessible.name:text+" · "+offer.title
                        ToolTip.visible:hovered;ToolTip.text:text
                        onClicked:modules.stop()
                        background:Rectangle {radius:22;color:parent.hovered?"#28ffffff":"transparent";border.width:parent.visualFocus?2:0;border.color:app.primary}
                    }
                    Canvas {
                        visible:offer.info?.busy?!!offer.info?.paused:!offer.tor;anchors.centerIn:parent;width:24;height:24
                        onVisibleChanged:if(visible)requestPaint()
                        onPaint:{
                            const p=getContext("2d")
                            p.fillStyle=app.mint;p.beginPath();p.moveTo(7,4);p.lineTo(20,12);p.lineTo(7,20);p.closePath();p.fill()
                        }
                    }
                }
                ColumnLayout {
                    spacing:3;Layout.fillWidth:true
                    Heading {text:offer.info?.busy?offer.info.title:offer.title+"  ·  "+(offer.info?.local?"в комплекте":offer.info?.download??"");font.pixelSize:17}
                    Note {
                        text:offer.info?.paused?"Приостановлено":offer.info?.message || (offer.tor?"Позволяет подключаться к Tor напрямую или через мосты и выбирать страну выхода.":"Dare загрузит и запустит тестовое видео, чтобы проверить, работает ли YouTube через выбранное подключение.")
                        color:offer.info?.message && !offer.info.busy && offer.info.message!=="Пауза"?app.warning:app.subtle
                    }
                }
            }
            RowLayout {
                Layout.alignment:Qt.AlignRight
                ActionButton {visible:!!offer.info?.busy;kind:"text";text:"Отменить";onClicked:modules.cancelDownload()}
                ActionButton {
                    objectName:"offer_"+offer.moduleKey
                    property bool tracking:!!offer.info?.busy && visible
                    onTrackingChanged:if(tracking)app.inlineControl=this
                    Component.onCompleted:if(tracking)app.inlineControl=this
                    Layout.alignment:Qt.AlignRight|Qt.AlignVCenter
                    kind:"filled"
                    enabled:!!offer.info && (offer.info.enabled || offer.info.busy)
                    text:offer.info?.busy?(offer.info.paused?"Продолжить":"Пауза"):offer.info?.message==="Пауза"?"Продолжить":offer.info?.message==="Продолжить загрузку"?"Продолжить":offer.info?.message?"Повторить":"Установить"
                    Accessible.name:text+" · "+offer.title
                    onClicked:if(offer.info.busy)modules.stop();else modules.start(offer.moduleKey,modules.source)
                }
            }
        }
    }


    function explainPort(index){proxyHelp.index=index;proxyHelp.open()}
    Sheet {
        id:proxyHelp;objectName:"proxyHelp"
        property int index:0
        readonly property string port:String(app.cfg.ports[index])
        readonly property string host:"127.0.0.1:"+port
        ColumnLayout {
            anchors.fill:parent;spacing:app.height<540?6:12
            Heading {text:app.portNames[proxyHelp.index];font.pixelSize:22}
            Note {text:["Dare выберет маршрут по вашим правилам.","Через этот порт работает только Tor. Он поддерживает TCP.","Трафик этого приложения пойдёт только через WARP."][proxyHelp.index]}
            Note {text:"Подключите Dare. В другом приложении выберите прокси HTTP или SOCKS5. Введите адрес и порт без логина и пароля."}
            Tile {text:"127.0.0.1";detail:"Адрес на этом компьютере";endSymbol:"\ue14d";onClicked:app.copy(text)}
            Tile {text:proxyHelp.port;detail:"Порт";endSymbol:"\ue14d";onClicked:app.copy(text)}
            Note {text:"Скопируйте ссылку или откройте инструкцию для Throne."}
            Flow {
                Layout.fillWidth:true;spacing:8
                ActionButton {text:"HTTP";onClicked:app.copy("http://"+proxyHelp.host)}
                ActionButton {objectName:"throneHint";text:"Для Throne";onClicked:{proxyHelp.close();throneHelp.open()}}
                ActionButton {text:"SOCKS5";onClicked:app.copy("socks5://"+proxyHelp.host)}
                ActionButton {text:"Готово";kind:"filled";onClicked:proxyHelp.close()}
            }
        }
    }

    Sheet {
        id:throneHelp;objectName:"throneHelp"
        readonly property string processes:"mihomo.exe\ntor.exe\nlyrebird.exe\nconjure-client.exe"
        ColumnLayout {
            anchors.fill:parent;spacing:app.height<540?6:10
            Heading {text:"TUN в Throne";font.pixelSize:22}
            Note {text:"Выключите TUN Dare. В Throne задайте SOCKS5 "+proxyHelp.host+". Перед общим правилом добавьте Direct для этих процессов. Не направляйте Tor обратно в Throne."}
            Note {text:throneHelp.processes}
            Note {text:"Исключения по имени затрагивают и другие копии этих программ. Если доступен выбор пути, укажите файлы из папки Dare."}
            Note {text:"Для обратной схемы выключите TUN Throne. TUN Dare уже исключает ThroneCore и sing-box."}
            RowLayout {
                ActionButton {objectName:"copyThrone";text:"Скопировать имена";onClicked:app.copy(throneHelp.processes)}
                ActionButton {text:"Готово";kind:"filled";onClicked:throneHelp.close()}
            }
        }
    }
    component Sheet: Popup {
        id:sheet
        width:Math.min(app.width-48,560)
        height:Math.min(app.height-48,implicitHeight)
        anchors.centerIn:Overlay.overlay
        modal:true;focus:true;padding:app.height<540?16:24
        onVisibleChanged:if(visible && !app.reduceMotion)reveal.restart()
        NumberAnimation {
            id:reveal;target:sheet;property:"scale";from:.98;to:1;duration:100;easing.type:Easing.OutCubic
        }
        onAboutToShow:snack.close()
        onOpened:Qt.callLater(function(){
            if(!sheet.opened || !sheet.activeFocus || app.activeFocusItem?.activeFocusOnTab)return
            const first=sheet.contentItem.nextItemInFocusChain(true)
            if(first && first.activeFocusOnTab)first.forceActiveFocus(backend.keyboardFocus?Qt.TabFocusReason:Qt.OtherFocusReason)
        })
        closePolicy:Popup.CloseOnEscape|Popup.CloseOnPressOutside
        background:Rectangle {radius:28;color:app.high}
        Overlay.modal:Rectangle {color:"#66000000"}
    }
    component FormArea: TextArea {
        // Tab moves between controls. Pasted lists keep any embedded tabs.
        Keys.onTabPressed:nextItemInFocusChain(true).forceActiveFocus(Qt.TabFocusReason)
        Keys.onBacktabPressed:nextItemInFocusChain(false).forceActiveFocus(Qt.BacktabFocusReason)
    }
    component PersistentBar: ScrollBar {
        id:barHandle
        policy:ScrollBar.AsNeeded
        visible:policy!==ScrollBar.AlwaysOff && size>0 && size<1 && (vertical?height:width)>0
        interactive:true
        hoverEnabled:true
        // Keep the hit area at the edge but inset the thumb on all sides.
        padding:6
        leftPadding:vertical?4:6
        topPadding:vertical?6:4
        minimumSize:Math.min(1,28/Math.max(1,vertical?availableHeight:availableWidth))
        contentItem:Rectangle {
            implicitWidth:6;implicitHeight:6;radius:3
            color:barHandle.pressed?app.primary:barHandle.hovered?app.subtle:"#8e909b"
        }
        background:null
    }
    component NamedScroll: ScrollView {
        id:view
        required property string scrollLabel
        ScrollBar.vertical:PersistentBar {
            parent:view; x:view.width-width;y:0;height:view.height;z:3
            Accessible.name:"Прокрутка по вертикали · "+view.scrollLabel
        }
        ScrollBar.horizontal:PersistentBar {
            parent:view; x:0;y:view.height-height;width:view.width;z:3
            Accessible.name:"Прокрутка по горизонтали · "+view.scrollLabel
        }
    }
    component Editor: NamedScroll {
        id:parentEditor
        required property string label
        scrollLabel:label
        property alias value:area.text
        property alias placeholder:area.placeholderText
        Layout.fillWidth:true;Layout.preferredHeight:Math.min(212,app.height-268)
        FormArea {
            id:area
            Accessible.name:parentEditor.label
            padding:12;rightPadding:22;color:app.ink
            font.family:"Roboto";font.pixelSize:14
            textFormat:TextEdit.PlainText
            placeholderTextColor:app.subtle
            wrapMode:TextEdit.Wrap
            background:Rectangle{color:app.surface;radius:4}
        }
    }
    Sheet {
        id:tunDialog
        ColumnLayout {
            anchors.fill:parent;spacing:14
            Heading {text:"Включить системный TUN?";font.pixelSize:22}
            Note {text:"Dare изменит маршруты и DNS Windows. Отключите другие TUN. SSH, ядра Throne и известные торрент-клиенты пойдут напрямую. Пиры смогут видеть ваш IP."}
            Note {text:"Windows запросит права для DareTun.exe. При выходе или перезапуске прокси TUN отключится. Трафик снова сможет идти напрямую."}
            RowLayout {
                Layout.alignment:Qt.AlignRight
                ActionButton {objectName:"tunCancel";text:"Отмена";kind:"text";onClicked:tunDialog.close()}
                ActionButton {
                    objectName:"tunConfirm";text:"Включить";kind:"filled"
                    enabled:!!app.net.tunnel.available && !app.net.tunnel.busy
                    onClicked:{tunDialog.close();backend.toggleTun()}
                }
            }
        }
    }
    Sheet {
        id:restoreDialog
        property string summary:""
        onClosed:backend.cancelRestore()
        ColumnLayout {
            anchors.fill:parent;spacing:14
            Heading {text:"Вернуть рабочие настройки?";font.pixelSize:22}
            Note {text:restoreDialog.summary}
            Note {text:"Dare заменит настройки подключения, мосты, профили WARP и маршруты. Удалённые записи могут вернуться. Активное соединение может прерваться."}
            Note {text:"Автозапуск и параметры приватности сохранятся."}
            RowLayout {
                Layout.alignment:Qt.AlignRight
                ActionButton {text:"Отмена";kind:"text";onClicked:restoreDialog.close()}
                ActionButton {objectName:"restoreConfirm";text:"Восстановить";onClicked:{backend.restoreWorking();restoreDialog.close()}}
            }
        }
    }
    Sheet {
        id:closeDialog
        ColumnLayout {
            anchors.fill:parent;spacing:16
            Heading {text:"При закрытии окна";font.pixelSize:24}
            Tile {
                text:app.cfg.tray?"Сворачивать в трей":"Сворачивать на панель задач"
                detail:app.cfg.tray?"Соединение останется активным. Для выхода откройте меню значка Dare в трее.":"Dare продолжит работать в свёрнутом окне."
                engaged:app.cfg.close_action!=="quit";endSymbol:engaged?"\ue5ca":""
                onClicked:{backend.setCloseAction("tray");closeDialog.close()}
            }
            Tile {
                text:"Выходить из Dare";detail:"При закрытии окна соединение прервётся."
                engaged:app.cfg.close_action==="quit";endSymbol:engaged?"\ue5ca":""
                onClicked:{backend.setCloseAction("quit");closeDialog.close()}
            }
            ActionButton {Layout.alignment:Qt.AlignRight;text:"Отмена";kind:"text";onClicked:closeDialog.close()}
        }
    }
    Sheet {
        id:logDialog
        onOpened:{follow.checked=true;logArea.text=backend.journal();logArea.cursorPosition=logArea.length}
        ColumnLayout {
            anchors.fill:parent;spacing:12
            RowLayout {
                Heading {text:"Журнал Tor";font.pixelSize:22}
                ActionButton {symbol:"\ue5cd";kind:"text";hint:"Закрыть";onClicked:logDialog.close()}
            }
            Note {text:"До 300 событий. Адреса и ключи скрыты."}
            NamedScroll {
                scrollLabel:"Журнал Tor"
                Layout.fillWidth:true;Layout.preferredHeight:Math.min(336,app.height-290)
                TextArea {
                    id:logArea;readOnly:true;selectByMouse:true;wrapMode:TextEdit.Wrap
                    Accessible.name:"Журнал Tor"
                    padding:12;rightPadding:22;color:app.ink;font.pixelSize:14;textFormat:TextEdit.PlainText
                    placeholderText:"Событий пока нет";placeholderTextColor:app.subtle
                    background:Rectangle{color:app.surface;radius:8}
                }
            }
            RowLayout {
                Toggle {id:follow;text:"Обновлять";checked:true}
                ActionButton {symbol:"\ue14d";text:"Копировать";enabled:!!logArea.text;onClicked:app.copy(logArea.text)}
            }
        }
        Timer {
            running:logDialog.opened && follow.checked;interval:1000;repeat:true
            onTriggered:{const s=backend.journal();if(logArea.text!==s){logArea.text=s;logArea.cursorPosition=logArea.length}}
        }
    }
    Sheet {
        id:modes
        ColumnLayout {
            anchors.fill:parent
            Heading {text:"Способ подключения";font.pixelSize:22}
            Repeater {
                model:app.cfg.transports
                delegate:Tile {
                    required property string modelData
                    required property int index
                    implicitHeight:app.height<540?48:54
                    text:modelData;endSymbol:app.cfg.transport===text?"\ue5ca":""
                    onClicked:{backend.mode(index);modes.close()}
                }
            }
        }
    }
    component CountryEntry: RowLayout {
        id:entry
        property alias text:codes.text
        property string label
        Field {
            id:codes
            placeholderText:entry.label
            topPadding:text?20:0;bottomPadding:0
            Txt {visible:!!codes.text;text:entry.label;x:16;y:5;color:app.primary;font.pixelSize:12}
        }
        ActionButton {symbol:"\ue8b6";hint:"Поиск · "+entry.label;kind:"text";onClicked:{picker.target=entry;present(picker)}}
        ActionButton {symbol:"\ue5cd";hint:"Очистить · "+entry.label;kind:"text";enabled:!!codes.text;onClicked:codes.clear()}
    }
    Sheet {
        id:countryDialog
        property int unknown:0
        readonly property var values:["auto","0","1"]
        onOpened:{
            allow.text=app.cfg.allowed;exclude.text=app.cfg.exclude;deny.text=app.cfg.deny
            strict.checked=app.cfg.strict_nodes;unknown=values.indexOf(app.cfg.geo_unknown)
            countryScroll.contentItem.contentY=0
        }
        ColumnLayout {
            anchors.fill:parent;spacing:8
            RowLayout {
                Heading {text:"Страны выхода";font.pixelSize:22}
                ActionButton {text:"По умолчанию";onClicked:{allow.text=app.cfg.defaultExits;exclude.text="";deny.text="";strict.checked=false;countryDialog.unknown=0}}
            }
            NamedScroll {
                id:countryScroll
                scrollLabel:"Страны выхода"
                Connections {
                    target:app
                    function onActiveFocusItemChanged() {
                        if(!countryDialog.opened || !countryScroll.activeFocus)return
                        const item=app.activeFocusItem
                        if(!item || !item.activeFocusOnTab)return
                        const view=countryScroll.contentItem
                        const y=item.mapToItem(countryFields,0,0).y
                        view.contentY=Math.max(0,Math.min(y,Math.max(view.contentY,y+item.height-view.height)))
                    }
                }
                Layout.fillWidth:true;Layout.preferredHeight:Math.min(countryFields.implicitHeight,app.height-208)
                contentWidth:availableWidth;clip:true
                ColumnLayout {
                    id:countryFields
                    width:countryScroll.availableWidth-20;spacing:8
                    Note {text:"Выход · "+(allow.text.trim().toUpperCase() || "выбирает Tor")
                        +(exclude.text.trim()?"\nБез выходов · "+exclude.text.trim().toUpperCase():"")
                        +(deny.text.trim()?"\nБез узлов · "+deny.text.trim().toUpperCase():"")}
                    CountryEntry {id:allow;label:"Предпочтительные выходы"}
                    Heading {text:"Исключения";font.pixelSize:16}
                    CountryEntry {id:exclude;label:"Исключить на выходе"}
                    CountryEntry {id:deny;label:"Исключить по всей цепочке"}
                    Toggle {id:strict;text:"Строгое исключение";hint:"Только для всей цепочки"}
                    Tile {
                        text:"Исключать неизвестные страны"
                        trailing:["Авто","Нет","Да"][countryDialog.unknown]
                        onClicked:countryDialog.unknown=(countryDialog.unknown+1)%3
                    }
                    Note {
                        visible:countryDialog.unknown!==1 && (countryDialog.unknown===2 || !!deny.text.trim())
                        text:"Tor может отклонить мост без данных о стране, включая Snowflake. Чтобы разрешить такие узлы, выберите «Нет» выше."
                    }
                    Note {text:"Ограничения сокращают выбор узлов и могут ухудшить доступность и анонимность. Для .onion нет обычного выхода."}
                }
            }
            RowLayout {
                ActionButton {text:"Очистить";kind:"text";onClicked:{allow.text="";exclude.text="";deny.text="";strict.checked=false;countryDialog.unknown=0}}
                Item {Layout.fillWidth:true}
                ActionButton {text:"Отмена";kind:"text";onClicked:countryDialog.close()}
                ActionButton {text:"Сохранить";kind:"filled";onClicked:if(backend.geography(allow.text,exclude.text,deny.text,strict.checked,countryDialog.values[countryDialog.unknown]))countryDialog.close()}
            }
        }
    }
    Sheet {
        id:picker
        property var target:null
        property string draft:""
        onOpened:{draft=target.text;query.clear();query.forceActiveFocus();countryRows.positionViewAtBeginning()}
        ColumnLayout {
            anchors.fill:parent;spacing:8
            Heading {text:picker.target?picker.target.label:"";font.pixelSize:22}
            Field {
                id:query
                placeholderText:"Название или код страны"
                leftPadding:60;rightPadding:52
                background:Rectangle {color:app.container;radius:28;border.color:app.primary;border.width:query.activeFocus?2:0}
                Sym {x:24;text:"\ue8b6";anchors.verticalCenter:parent.verticalCenter}
                ActionButton {anchors.right:parent.right;anchors.verticalCenter:parent.verticalCenter;symbol:"\ue5cd";kind:"text";visible:!!query.text;hint:"Очистить поиск";onClicked:query.clear()}
                onTextChanged:{countryRows.currentIndex=0;countryRows.positionViewAtBeginning()}
                Keys.onDownPressed:countryRows.focusRow(0)
                onAccepted:if(countryRows.count===1) picker.draft=backend.toggleCountry(picker.draft,countryRows.model[0].code)
            }
            ListView {
                id:countryRows
                function focusRow(n,reason=Qt.TabFocusReason) {
                    if(!count)return
                    currentIndex=Math.max(0,Math.min(n,count-1))
                    positionViewAtIndex(currentIndex,ListView.Contain)
                    currentItem?.forceActiveFocus(reason)
                }
                function toggleRow(n,code,keyboard) {
                    // Changing the draft recreates the delegates. Restore focus from the view.
                    const y=contentY
                    picker.draft=backend.toggleCountry(picker.draft,code)
                    forceLayout()
                    contentY=y
                    focusRow(n,keyboard?Qt.TabFocusReason:Qt.MouseFocusReason)
                }
                Layout.fillWidth:true;Layout.preferredHeight:Math.min(336,app.height-292);clip:true
                model:picker.visible?backend.countryList(query.text,picker.draft):[]
                ScrollBar.vertical:PersistentBar {Accessible.name:"Прокрутка списка стран"}
                Note {anchors.centerIn:parent;visible:!countryRows.count;text:"Совпадений нет"}
                delegate:Tile {
                    required property var modelData
                    required property int index
                    activeFocusOnTab:activeFocus || ListView.isCurrentItem
                    Keys.onDownPressed:countryRows.focusRow(index+1)
                    Keys.onUpPressed:if(index===0)query.forceActiveFocus(Qt.BacktabFocusReason);else countryRows.focusRow(index-1)
                    onActiveFocusChanged:if(activeFocus)countryRows.positionViewAtIndex(index,ListView.Contain)
                    width:ListView.view.width-16
                    text:modelData.title;trailing:modelData.code.toUpperCase()
                    endSymbol:modelData.chosen?"\ue5ca":""
                    Accessible.checkable:true;Accessible.checked:modelData.chosen
                    onClicked:countryRows.toggleRow(index,modelData.code,visualFocus)
                }
            }
            RowLayout {
                Txt {Layout.fillWidth:true;text:picker.draft.toUpperCase()||"Нет выбранных стран";color:app.subtle}
                ActionButton {text:"Отмена";kind:"text";onClicked:picker.close()}
                ActionButton {text:"Готово";kind:"filled";onClicked:{picker.target.text=picker.draft;picker.close()}}
            }
        }
    }
    Dialogs.FileDialog {
        id:textFile
        property bool forBridges:true
        nameFilters:["Текстовые файлы (*.txt *.list *.conf)","Все файлы (*)"]
        onAccepted:loadText(selectedFile)
        function loadText(url) {
            const value=backend.importText(url,forBridges)
            if(!value)return
            if(forBridges)bridgeInput.value+=(bridgeInput.value?"\n":"")+value
            else {
                if(url)sourceName.text=backend.importSource(url)
                listInput.value=value
            }
        }
    }
    Sheet {
        id:checkOff
        property string key:""
        ColumnLayout {
            anchors.fill:parent
            Heading {text:"Разовая проверка"}
            Note {text:"Проверить выключенный мост? Автоподключение к нему останется выключенным."}
            RowLayout {
                Item {Layout.fillWidth:true}
                ActionButton {text:"Отмена";kind:"text";onClicked:checkOff.close()}
                ActionButton {text:"Проверить";onClicked:{checkOff.close();backend.pingBridge(checkOff.key,true)}}
            }
        }
    }
    Sheet {
        id:removeBridges
        property int amount:0
        property bool stopTor:false
        onAboutToShow:stopTor=backend.stopsTor(bridgeInput.value)
        ColumnLayout {
            anchors.fill:parent;spacing:12
            Heading {text:removeBridges.amount===1?"Удалить мост?":"Удалить выбранные мосты?";font.pixelSize:22}
            Note {visible:removeBridges.amount>1;text:"Количество мостов для удаления — "+removeBridges.amount}
            Note {visible:removeBridges.stopTor;text:"Включённых мостов не останется. Dare выключит Tor и сохранит режим «Только из списка»."}
            Note {text:"Удаление можно отменить до следующего изменения настроек."}
            RowLayout {
                Item {Layout.fillWidth:true}
                ActionButton {text:"Отмена";kind:"text";onClicked:removeBridges.close()}
                ActionButton {text:removeBridges.stopTor?"Удалить и выключить Tor":"Удалить";onClicked:{removeBridges.close();if(backend.saveBridges(bridgeInput.value))editBridges.close()}}
            }
        }
    }
    Dialogs.FileDialog {
        id:qrFile
        nameFilters:["QR (*.png *.jpg *.jpeg)"]
        onAccepted:backend.scan(selectedFile)
    }
    // Desktop adaptation of exteraGram CameraScanActivity. See THIRD_PARTY.md.
    Popup {
        id:finder;objectName:"cameraScanner"
        anchors.centerIn:Overlay.overlay
        modal:true;focus:true;padding:0
        width:app.width;height:app.height
        background:Rectangle {color:"black"}
        closePolicy:Popup.CloseOnEscape
        property bool completed:false
        onOpened:completed=false
        onClosed:if(!completed)backend.cancelTask()
        Connections {
            target:backend
            function onPreviewChanged(){if(finder.visible && !backend.cameraPreview){finder.completed=true;finder.close()}}
        }
        contentItem:Item {
            Image {
                id:video;anchors.fill:parent;source:backend.cameraPreview
                fillMode:Image.PreserveAspectFit;cache:false
            }
            Item {
                id:mask;anchors.centerIn:parent;width:video.paintedWidth;height:video.paintedHeight
                readonly property var box:backend.cameraBox
                readonly property int stateCode:box[4] || 0
                property bool suggestDistance:false
                Timer {
                    interval:4500;repeat:true;running:finder.visible && !!backend.cameraPreview && !mask.stateCode
                    onRunningChanged:if(!running)mask.suggestDistance=false
                    onTriggered:mask.suggestDistance=true
                }
                readonly property real side:Math.min(width,height)/1.5
                property real appear:backend.cameraPreview?1:0
                Behavior on appear {enabled:!app.reduceMotion;NumberAnimation {duration:430;easing.type:Easing.OutBack;easing.overshoot:.6}}
                property real capture:stateCode?1:0
                Behavior on capture {enabled:!app.reduceMotion;NumberAnimation {duration:300;easing.type:Easing.OutCubic}}
                property rect targetBox:Qt.rect(0,0,0,0)
                onBoxChanged:if(box[4])targetBox=Qt.rect(box[0]*width,box[1]*height,(box[2]-box[0])*width,(box[3]-box[1])*height)
                property real bx:targetBox.x
                property real by:targetBox.y
                property real bw:targetBox.width
                property real bh:targetBox.height
                Behavior on bx {enabled:!app.reduceMotion && mask.capture>.5;NumberAnimation {duration:32}}
                Behavior on by {enabled:!app.reduceMotion && mask.capture>.5;NumberAnimation {duration:32}}
                Behavior on bw {enabled:!app.reduceMotion && mask.capture>.5;NumberAnimation {duration:32}}
                Behavior on bh {enabled:!app.reduceMotion && mask.capture>.5;NumberAnimation {duration:32}}
                readonly property rect lastBox:Qt.rect(bx,by,bw,bh)
                readonly property real cx:width/2+(lastBox.x+lastBox.width/2-width/2)*capture
                readonly property real cy:height/2+(lastBox.y+lastBox.height/2-height/2)*capture
                readonly property real rw:(side+(lastBox.width-side)*capture)*(.5+.5*appear)
                readonly property real rh:(side+(lastBox.height-side)*capture)*(.5+.5*appear)
                readonly property real leftEdge:cx-rw/2
                readonly property real topEdge:cy-rh/2
                readonly property color shade:Qt.rgba(0,0,0,1-(.5-.25*capture)*Math.min(1,appear))
                Rectangle {width:parent.width;height:mask.topEdge;color:mask.shade}
                Rectangle {width:parent.width;y:mask.topEdge+mask.rh;height:parent.height-y;color:mask.shade}
                Rectangle {width:mask.leftEdge;y:mask.topEdge;height:mask.rh;color:mask.shade}
                Rectangle {x:mask.leftEdge+mask.rw;width:parent.width-x;y:mask.topEdge;height:mask.rh;color:mask.shade}
                Rectangle {x:mask.leftEdge;y:mask.topEdge;width:mask.rw;height:mask.rh;color:"black";opacity:Math.max(0,1-mask.appear)}
                Repeater {
                    model:4
                    Canvas {
                        required property int index
                        readonly property real arm:Math.max(8,Math.min(mask.rw,mask.rh)/2*(1-Math.min(1,Math.pow(mask.appear,1.8)))+20*Math.min(1,Math.pow(mask.appear,1.8)))
                        width:arm+8;height:width
                        x:mask.leftEdge+(index%2?mask.rw-width+4:-4)
                        y:mask.topEdge+(index>1?mask.rh-height+4:-4)
                        transform:Scale {origin.x:width/2;origin.y:height/2;xScale:index%2?-1:1;yScale:index>1?-1:1}
                        opacity:Math.min(1,mask.appear)
                        onArmChanged:requestPaint()
                        onPaint:{
                            const p=getContext("2d");p.reset();p.lineWidth=4;p.lineCap="round";p.strokeStyle="white"
                            p.beginPath();p.moveTo(4,arm+4);p.lineTo(4,11);p.quadraticCurveTo(4,4,11,4);p.lineTo(arm+4,4);p.stroke()
                        }
                    }
                }
            }
            Txt {
                anchors.horizontalCenter:parent.horizontalCenter;y:Math.max(20,(parent.height-mask.side)/4-14)
                text:backend.cameraPreview?"Сканировать QR-код":"Включаем камеру…"
                font.pixelSize:22;font.weight:600;color:"white";opacity:1-mask.capture
            }
            Rectangle {
                anchors.horizontalCenter:parent.horizontalCenter;anchors.bottom:parent.bottom;anchors.bottomMargin:16
                width:Math.min(parent.width-40,580);height:scanHint.implicitHeight+20
                radius:18;color:"#c0111318"
                Txt {
                    id:scanHint;objectName:"scanHint";anchors.centerIn:parent;width:parent.width-32
                    horizontalAlignment:Text.AlignHCenter;wrapMode:Text.Wrap;elide:Text.ElideNone
                    color:mask.stateCode===2?app.mint:"white"
                    text:mask.stateCode===2?"Мост распознан. Проверьте его в списке.":
                         mask.stateCode===1?"Код прочитан, но мосты Tor в нём не найдены. Покажите QR с адресом моста или вставьте строку вручную.":
                         mask.stateCode===3?"Вижу контур, но код не читается. Уберите блики, немного отодвиньте код и держите его неподвижно.":
                         mask.suggestDistance?"Код пока не виден. Увеличьте его на экране или поднесите ближе. Проверьте освещение.":
                         "Покажите QR-код моста Tor целиком. Оставьте светлую рамку вокруг кода."
                }
            }
            ActionButton {x:16;y:16;symbol:"\ue5c4";hint:"Назад";onClicked:finder.close()}
        }
    }
    Sheet {
        id:editBridges
        property bool adding:false
        property string previous:""
        onClosed:{adding=false;previous="";if(app.net.task==="qr")backend.cancelTask()}
        onOpened:{previous=backend.bridgeText();bridgeInput.value=adding?"":previous}
        ColumnLayout {
            anchors.fill:parent;spacing:12
            Heading {text:editBridges.adding?"Новые мосты":"Список мостов";font.pixelSize:22}
            Note {text:editBridges.adding?"По одному мосту на строку. Сохранённые мосты останутся.":"По одному мосту на строку. При сохранении список будет заменён."}
            RowLayout {
                Layout.fillWidth:true;spacing:8;uniformCellSizes:true
                ActionButton {
                    Layout.fillWidth:true;text:"Вставить";hint:"Вставить из буфера обмена"
                    onClicked:{textFile.forBridges=true;textFile.loadText("")}
                }
                ActionButton {
                    Layout.fillWidth:true;text:"Из файла";hint:"Открыть текстовый файл"
                    onClicked:{textFile.forBridges=true;present(textFile)}
                }
                ActionButton {
                    Layout.fillWidth:true;text:"QR-файл";hint:"Прочитать QR-код с изображения"
                    enabled:!app.net.task;onClicked:present(qrFile)
                }
                ActionButton {
                    objectName:"openCamera";Layout.fillWidth:true;engaged:finder.visible
                    text:engaged?"Стоп":"Камера";hint:engaged?"Остановить поиск":"Сканировать QR-код"
                    enabled:!app.net.task;onClicked:{finder.open();backend.scan("")}
                }
            }
            Editor {id:bridgeInput;label:"Список мостов";Layout.preferredHeight:Math.max(58,Math.min(212,app.height-368));placeholder:"obfs4 …"}
            RowLayout {
                Item {Layout.fillWidth:true}
                ActionButton {text:"Отмена";kind:"text";onClicked:editBridges.close()}
                ActionButton {
                    objectName:"saveBridges";text:editBridges.adding?"Добавить":"Сохранить";kind:"filled"
                    enabled:app.net.task!=="qr" && (!editBridges.adding || !!bridgeInput.value.trim())
                    onClicked:{
                        if(editBridges.adding){
                            if(backend.saveBridges([editBridges.previous,bridgeInput.value].filter(Boolean).join("\n")))editBridges.close()
                            return
                        }
                        const n=backend.removedBridges(bridgeInput.value)
                        if(n>0){removeBridges.amount=n;present(removeBridges)}
                        else if(n===0 && backend.saveBridges(bridgeInput.value))editBridges.close()
                    }
                }
            }
        }
    }
    Sheet {
        id:resetDialog
        ColumnLayout {
            anchors.fill:parent;spacing:16
            Heading {text:"Сбросить настройки Tor?";font.pixelSize:22}
            Note {text:"Вернутся автоматический подбор, фоновая проверка и набор из четырёх мостов. Ограничения стран снимутся. Список и флаги мостов сохранятся."}
            RowLayout {
                Item {Layout.fillWidth:true}
                ActionButton {text:"Отмена";kind:"text";onClicked:resetDialog.close()}
                ActionButton {text:"Сбросить";onClicked:{backend.resetTor();resetDialog.close()}}
            }
        }
    }
    Sheet {
        id:fallbackDialog
        ColumnLayout {
            anchors.fill:parent
            Heading {text:"Остальные домены";font.pixelSize:22}
            Note {text:"Если выбрать прямое подключение, сайты увидят ваш обычный IP."}
            Repeater {
                model:["Tor","WARP","Напрямую","Авто"]
                delegate:Tile {
                    required property string modelData
                    required property int index
                    text:modelData;endSymbol:app.cfg.fallback===text?"\ue5ca":""
                    onClicked:{backend.fallback(index);fallbackDialog.close()}
                }
            }
        }
    }
    Sheet {
        id:editRoute
        property string group:""
        property string original:""
        property bool enabledRule:true
        property int targetIndex:0
        property int revision:0
        function selectRule(row) {
            group=row.group;original=row.key;enabledRule=row.active;targetIndex=row.target
            revision=app.cfg.revision
            editHost.text=row.key
            open()
        }
        function submit(action) {
            if(backend.editRule(group,original,editHost.text,targetIndex,action,revision))close()
        }
        ColumnLayout {
            anchors.fill:parent;spacing:8
            Heading {text:"Правило домена";font.pixelSize:22}
            Field {id:editHost;readOnly:editRoute.group==="builtin";placeholderText:"Домен"}
            Note {text:editHost.readOnly?"Сброс вернёт встроенное назначение.":"Для точного совпадения поставьте = перед доменом. Без него правило действует и для поддоменов."}
            RowLayout {
                Repeater {
                    model:["Tor","WARP","Напрямую","Авто"]
                    delegate:ActionButton {
                        required property string modelData
                        required property int index
                        selectable:true;selected:editRoute.targetIndex===index
                        text:modelData;onClicked:editRoute.targetIndex=index
                    }
                }
            }
            Note {visible:editRoute.targetIndex===2;text:"Сайт увидит ваш обычный IP."}
            RowLayout {
                ActionButton {text:editRoute.enabledRule?"Отключить":"Включить";kind:"text";onClicked:editRoute.submit("toggle")}
                ActionButton {text:editHost.readOnly?"Сбросить":"Удалить";kind:"text";onClicked:editRoute.submit("delete")}
                Item {Layout.fillWidth:true}
                ActionButton {text:editRoute.group && !editHost.readOnly?"Сохранить как своё":"Сохранить";kind:"filled";onClicked:editRoute.submit("save")}
            }
        }
    }
    Sheet {
        id:clearAvailability
        ColumnLayout {
            anchors.fill:parent
            Heading {text:"Очистить историю проверок?";font.pixelSize:22}
            Note {text:"Удалятся данные о доступности каналов и смене маршрутов за сутки. История подключений и журнал Tor сохранятся. Отменить удаление нельзя."}
            RowLayout {
                Item {Layout.fillWidth:true}
                ActionButton {text:"Отмена";kind:"text";onClicked:clearAvailability.close()}
                ActionButton {
                    objectName:"confirmClearAvailability";text:"Очистить"
                    onClicked:{clearAvailability.close();backend.clearAvailability()}
                }
            }
        }
    }
    Sheet {
        id:clearRules
        onOpened:{dropMine.checked=false;dropImported.checked=false}
        ColumnLayout {
            anchors.fill:parent
            Heading {text:"Сбросить маршруты?";font.pixelSize:22}
            Note {text:"Вернутся встроенные правила и автоматический выбор для остальных доменов. Прямые зоны будут выключены. Временные исключения сохранятся."}
            Toggle {id:dropMine;text:"Удалить свои правила · "+app.cfg.ruleCount}
            Toggle {id:dropImported;text:"Удалить импорт · "+app.cfg.imported}
            RowLayout {
                Item {Layout.fillWidth:true}
                ActionButton {text:"Отмена";kind:"text";onClicked:clearRules.close()}
                ActionButton {text:"Сбросить";onClicked:if(backend.resetRoutes(dropMine.checked,dropImported.checked))clearRules.close()}
            }
        }
    }
    Sheet {
        id:importRules
        property var report: null
        property bool loading:false
        property string originalText:""
        onClosed:loading=false
        Connections {
            target:backend
            function onGeoReady(value) {
                if(!importRules.loading)return
                importRules.loading=false
                if(listInput.value!==importRules.originalText){
                    importRules.report={ok:false,text:"Текст изменён. Загрузите список заново."}
                    return
                }
                if(!value){
                    importRules.report={ok:false,text:"Не удалось загрузить оба списка через Tor. Попробуйте ещё раз."}
                    return
                }
                listRoute.currentIndex=0
                sourceName.text="itdoginfo · GeoBlock + Google AI"
                listInput.value=value
                previewList.clicked()
            }
        }
        readonly property var routes:["Tor","WARP","Напрямую","Авто"]
        onOpened:{otherRoute.currentIndex=app.cfg.fallbackIndex;report=null}
        ColumnLayout {
            anchors.fill:parent
            RowLayout {
                Heading {text:"Импорт списка";font.pixelSize:22}
                ActionButton {text:"Из файла";onClicked:{textFile.forBridges=false;present(textFile)}}
                ActionButton {text:"Вставить";kind:"text";onClicked:{textFile.forBridges=false;textFile.loadText("")}}
            }
            RowLayout {
                Note {text:"Источник"}
                Field {id:sourceName;text:"Switchy";placeholderText:"Название источника";maximumLength:80;onTextChanged:importRules.report=null}
            }
            ActionButton {
                id:geoButton
                kind:"text";enabled:!importRules.loading
                text:importRules.loading?"Загрузка через Tor…":"GitHub · GeoBlock + Google AI → Tor"
                hint:"Списки itdoginfo через Tor. Перед применением проверьте домены."
                onClicked:{
                    importRules.originalText=listInput.value
                    importRules.loading=backend.fetchGeo()
                }
            }
            Editor {id:listInput;label:"Домены или Switchy";Layout.preferredHeight:Math.min(112,Math.max(52,app.height-462));placeholder:"Домены или Switchy. Для обновления сохраните имя источника.";onValueChanged:importRules.report=null}
            RowLayout {
                Note {text:"Список"}
                Choice {id:listRoute;model:importRules.routes;Accessible.name:"Домены списка";onCurrentIndexChanged:importRules.report=null}
                Note {text:"Остальные"}
                Choice {id:otherRoute;model:importRules.routes;Accessible.name:"Остальные домены";onCurrentIndexChanged:importRules.report=null}
            }
            Note {text:importRules.report?importRules.report.text:""}
            RowLayout {
                ActionButton {id:previewList;text:"Предпросмотр";onClicked:importRules.report=backend.preview(listInput.value,listRoute.currentIndex,sourceName.text,otherRoute.currentIndex)}
                Item {Layout.fillWidth:true}
                ActionButton {id:addList;text:"Добавить";kind:"filled";enabled:!importRules.loading && !!importRules.report && importRules.report.ok;onClicked:if(backend.accept(listInput.value,listRoute.currentIndex,sourceName.text,otherRoute.currentIndex))importRules.close()}
            }
        }
    }
    component PortRow: ColumnLayout {
        id:portRow
        required property int number
        required property string problem
        property alias text:input.text
        property alias selected:box.checked
        function edit() { input.forceActiveFocus();input.selectAll() }
        signal submit()
        Layout.fillWidth:true
        spacing:2
        RowLayout {
            spacing:24
            Toggle {
                id:box;objectName:"portToggle"+portRow.number
                text:app.portNames[portRow.number]
                Layout.leftMargin:-12;Layout.rightMargin:-12
                enabled:portRow.number!==0
                checked:portRow.number===0
                opacity:enabled?1:.82
                Accessible.description:enabled?"":"Всегда включён"
                onClicked:if(checked)portRow.edit()
            }
            Field {
                id:input;objectName:"portField"+portRow.number
                enabled:portRow.selected
                opacity:enabled?1:.5
                Layout.fillWidth:false;Layout.preferredWidth:126
                Accessible.name:"Номер порта · "+app.portNames[portRow.number]
                error:portRow.problem
                inputMethodHints:Qt.ImhDigitsOnly
                horizontalAlignment:TextInput.AlignHCenter
                font.pixelSize:18;font.weight:500
                onAccepted:portRow.submit()
            }
        }
        Note {
            visible:!!text
            text:portRow.problem || (portRow.selected?app.portRequirement(portRow.number):"")
            color:portRow.problem?app.warning:app.subtle
        }
    }
    Sheet {
        id:portsDialog
        width:Math.min(app.width-48,460)
        closePolicy:Popup.CloseOnEscape
        property string message:""
        property bool submitting:false
        readonly property var errors:backend.portErrors(general.text,torPort.text,warpPort.text,torPort.selected,warpPort.selected)
        readonly property bool dirty: Number(general.text)!==app.cfg.ports[0]
            || torPort.selected!==app.cfg.listeners[1] || warpPort.selected!==app.cfg.listeners[2]
            || (torPort.selected && Number(torPort.text)!==app.cfg.ports[1])
            || (warpPort.selected && Number(warpPort.text)!==app.cfg.ports[2])
        readonly property bool valid: !errors.some(v=>!!v)
        function applyPorts() {
            if (!valid || !dirty || submitting) return
            submitting=true
            const ok=backend.ports(general.text,torPort.text,warpPort.text,torPort.selected,warpPort.selected)
            submitting=false
            if(ok){ close(); app.toast("Порты сохранены") }
        }
        onAboutToShow:{
            snack.close()
            general.text=app.cfg.ports[0];torPort.text=app.cfg.ports[1];warpPort.text=app.cfg.ports[2]
            torPort.selected=app.cfg.listeners[1];warpPort.selected=app.cfg.listeners[2]
            message=""
        }
        onOpened:general.edit()
        onErrorsChanged:message=""
        ColumnLayout {
            anchors.fill:parent;spacing:app.height<540?6:12
            Heading {text:"Порты прокси";font.pixelSize:24}
            Note {text:"127.0.0.1  ·  HTTP и SOCKS5"}
            PortRow {id:general;number:0;problem:portsDialog.errors[0];onSubmit:portsDialog.applyPorts()}
            PortRow {id:torPort;number:1;problem:portsDialog.errors[1];onSubmit:portsDialog.applyPorts()}
            PortRow {id:warpPort;number:2;problem:portsDialog.errors[2];onSubmit:portsDialog.applyPorts()}
            Note {
                visible:!!text
                color:portsDialog.message?app.warning:app.subtle
                text:portsDialog.message || (app.net.running && portsDialog.dirty?"Соединение может ненадолго прерваться.":"")
            }
            RowLayout {
                Item {Layout.fillWidth:true}
                ActionButton {text:"Отмена";kind:"text";onClicked:portsDialog.close()}
                ActionButton {
                    objectName:"savePorts";text:"Сохранить";kind:"filled"
                    enabled:portsDialog.dirty && portsDialog.valid && !portsDialog.submitting
                    onClicked:portsDialog.applyPorts()
                }
            }
        }
    }
    Sheet {
        id:removeProfile
        property int slot:0
        ColumnLayout {
            anchors.fill:parent
            Heading {text:"Удалить профиль WARP?";font.pixelSize:22}
            Note {text:"Оригинальный файл на диске сохранится."}
            RowLayout {Item {Layout.fillWidth:true}
                ActionButton {text:"Отмена";kind:"text";onClicked:removeProfile.close()}
                ActionButton {text:"Удалить";onClicked:{backend.removeProfile(removeProfile.slot);removeProfile.close()}}
            }
        }
    }
}
