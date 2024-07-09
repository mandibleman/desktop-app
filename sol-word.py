import sys
from PyQt6.QtWidgets import QApplication, QMainWindow, QTextEdit, QVBoxLayout, QWidget
from PyQt6.QtGui import QKeyEvent, QTextCursor
from PyQt6.QtCore import Qt

class WordProcessor(QMainWindow):
    def __init__(self):
        super().__init__()
        self.initUI()

    def initUI(self):
        self.setWindowTitle('Word Processor')
        self.setGeometry(100, 100, 800, 600)

        self.centralWidget = QWidget(self)
        self.setCentralWidget(self.centralWidget)
        
        self.layout = QVBoxLayout(self.centralWidget)
        
        self.textEdit = CustomTextEdit(self)
        self.textEdit.textChanged.connect(self.onTextChanged)
        self.layout.addWidget(self.textEdit)
        
        self.displayEdit = QTextEdit(self)
        self.displayEdit.setReadOnly(True)
        self.layout.addWidget(self.displayEdit)
        
        self.currentWord = ''
        self.displayText = ''

    def onTextChanged(self):
        cursor = self.textEdit.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.textEdit.setTextCursor(cursor)

        text = self.textEdit.toPlainText()
        if text:
            last_char = text[-1]
            if last_char in (' ', '.', ',', ';', '!', '?', '\n', '\t'):
                self.displayText += self.currentWord + last_char
                self.currentWord = ''
                self.displayEdit.setPlainText(self.displayText)
            else:
                self.currentWord += last_char

    def deletePreviousWord(self):
        if self.currentWord:
            self.currentWord = ''
        else:
            words = self.displayText.rstrip().rsplit(' ', 1)
            if len(words) > 1:
                self.displayText = ' '.join(words[:-1]) + ' '
            else:
                self.displayText = ''
        self.displayEdit.setPlainText(self.displayText)

class CustomTextEdit(QTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.wordProcessor = parent

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self.wordProcessor.deletePreviousWord()
            text = self.toPlainText().rsplit(' ', 1)
            if len(text) > 1:
                self.setPlainText(text[0] + ' ')
            else:
                self.setPlainText('')
            self.moveCursor(QTextCursor.MoveOperation.End)
        else:
            super().keyPressEvent(event)

if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = WordProcessor()
    window.show()
    sys.exit(app.exec())