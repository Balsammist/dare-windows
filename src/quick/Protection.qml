import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

ApplicationWindow {
    id:gate
    objectName:"portableWindow"
    title:"Dare Portable"
    color:"#111318"
    width:650;height:620;minimumWidth:500;minimumHeight:480
    font.family:"Roboto"
    property bool withPassword:profile.existing
    property string problem:""
    component LabelText: Text {
        color:"#c4c6d0";font.pixelSize:15;wrapMode:Text.Wrap
        Layout.fillWidth:true
    }
    component Entry: TextField {
        Layout.fillWidth:true;implicitHeight:52
        color:"#e2e2eb";placeholderTextColor:"#b7bfd2";font.pixelSize:16
        echoMode:TextInput.Password;leftPadding:16
        background:Rectangle {radius:14;color:"#222730";border.width:parent.activeFocus?2:1;border.color:parent.activeFocus?"#aec7ff":"#606778"}
        onTextEdited:gate.problem=""
    }
    component Option: Button {
        id:choice;required property bool locked
        required property string note
        Layout.fillWidth:true;implicitHeight:details.implicitHeight+32
        onClicked:{gate.withPassword=locked;gate.problem="";if(locked)pass.forceActiveFocus()}
        background:Rectangle {
            radius:18;color:parent.locked===gate.withPassword?"#23334e":"#1d2027"
            border.width:parent.activeFocus||parent.locked===gate.withPassword?2:0
            border.color:"#aec7ff"
        }
        contentItem:RowLayout {
            spacing:14
            Rectangle {
                Layout.leftMargin:10;implicitWidth:20;implicitHeight:20;radius:10;color:"transparent"
                border.width:2;border.color:"#aec7ff"
                Rectangle {anchors.centerIn:parent;width:10;height:10;radius:5;color:"#aec7ff";visible:choice.locked===gate.withPassword}
            }
            ColumnLayout {
                id:details;spacing:5;Layout.rightMargin:10
                LabelText {text:choice.text;color:"#e2e2eb";font.pixelSize:17;font.weight:600}
                LabelText {text:choice.note}
            }
        }
    }
    ScrollView {
        id:view;anchors.fill:parent;clip:true;contentWidth:availableWidth
        contentHeight:form.implicitHeight+56
        ColumnLayout {
            id:form;width:Math.min(510,view.availableWidth-48)
            x:(view.availableWidth-width)/2;y:Math.max(26,(view.height-height)/2);spacing:14
            RowLayout {
                Image {source:"../dare.svg";sourceSize.width:36;sourceSize.height:36}
                LabelText {text:"Dare Portable";font.pixelSize:20;font.weight:600;color:"#aec7ff"}
            }
            LabelText {text:profile.existing?"Откройте профиль":"Как защитить профиль?";font.pixelSize:29;color:"#e2e2eb";font.weight:600}
            LabelText {text:profile.existing?"Введите пароль профиля Dare, чтобы расшифровать ключи WARP и мосты Tor. Это не пароль Windows.":"Dare шифрует ключи WARP и адреса мостов Tor. Для подключения пароль не нужен."}
            Option {
                visible:!profile.existing;locked:false;objectName:"noPassword"
                text:"Без пароля на этом компьютере"
                note:"Выберите для личного ПК. Windows откроет профиль только в вашей учётной записи на этом компьютере."
            }
            Option {
                visible:!profile.existing;locked:true;objectName:"usePassword"
                text:"С паролем для переноса"
                note:"Для флешки или другого ПК. Придумайте пароль для открытия профиля при каждом запуске. Dare не хранит пароль и не сможет его восстановить."
            }
            Entry {
                id:pass;objectName:"pass";visible:gate.withPassword
                placeholderText:profile.existing?"Пароль":"Пароль от 10 символов"
                onAccepted:if(profile.existing)go.click();else again.forceActiveFocus()
            }
            Entry {id:again;objectName:"again";visible:!profile.existing && gate.withPassword;placeholderText:"Повторите пароль";onAccepted:go.click()}
            LabelText {visible:!!text;text:gate.problem;color:"#ffb4ab"}
            Button {
                id:go;objectName:"unlock";Layout.fillWidth:true;implicitHeight:50
                text:profile.existing?"Открыть Dare":gate.withPassword?"Защитить профиль":"Продолжить без пароля"
                background:Rectangle {color:parent.down?"#92afe7":"#aec7ff";radius:25;border.width:parent.visualFocus?3:0;border.color:"white"}
                contentItem:Text {text:go.text;color:"#102e60";font.pixelSize:16;font.weight:600;horizontalAlignment:Text.AlignHCenter;verticalAlignment:Text.AlignVCenter}
                onClicked:{
                    gate.problem=profile.accept(gate.withPassword,pass.text,again.text)
                    if(!gate.problem)gate.close()
                }
            }
        }
    }
}
