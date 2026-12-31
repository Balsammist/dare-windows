import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

ApplicationWindow {
    id: gate
    title: "Dare"
    objectName: "existingProfile"
    width: 620; height: 490; minimumWidth: 440; minimumHeight: 390
    color: "#111318"
    font.family: "Roboto"
    property string decision: ""
    component Copy: Text {
        Layout.fillWidth: true
        color: "#c4c6d0"; font.pixelSize: 16; wrapMode: Text.Wrap
    }
    component Choice: Button {
        id: option
        property bool primary: false
        Layout.fillWidth: true; implicitHeight: 50
        background: Rectangle {
            radius: 25
            color: option.primary ? (option.hovered ? "#c9daff" : "#aec7ff") : (option.hovered ? "#30394a" : "#212835")
            border.width: option.activeFocus ? 2 : 0; border.color: "#ffffff"
        }
        contentItem: Text {
            text: option.text; color: option.primary ? "#102e60" : "#c7dbff"
            font.pixelSize: 16; font.weight: 600
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        }
        onClicked: { gate.decision = objectName; gate.close() }
    }
    ScrollView {
        id: view
        anchors.fill: parent; clip: true; contentWidth: availableWidth
        contentHeight: form.implicitHeight + 56
        ColumnLayout {
            id: form
            width: Math.min(500, view.availableWidth - 56)
            x: (view.availableWidth - width)/2; y: Math.max(28, (view.height-height)/2)
            spacing: 16
            RowLayout {
                spacing: 12
                Image {source: "../dare.svg"; sourceSize.width: 40; sourceSize.height: 40}
                Copy {text: "Dare"; font.pixelSize: 22; font.weight: 600; color: "#aec7ff"}
            }
            Copy {text: "Нашли ваш профиль"; font.pixelSize: 30; font.weight: 600; color: "#e2e2eb"}
            Copy {text: "На этом компьютере уже есть настройки Dare. Можно продолжить с прежними ключами WARP, мостами Tor и правилами подключения."}
            Copy {text: "Если начнёте заново, Dare сохранит прежний профиль в отдельной папке и откроет первую настройку."; font.pixelSize: 15}
            Choice {Layout.topMargin: 10; objectName: "reuse"; text: "Использовать профиль"; primary: true; focus: true}
            Choice {objectName: "fresh"; text: "Настроить заново"}
        }
    }
}
