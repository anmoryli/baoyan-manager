; 测试用的“被启动程序”：启动后写一个标记文件，用来验证启动器确实拉起了应用。
Unicode true
Name "marker"
OutFile "/work/out/baoyan-app.exe"
RequestExecutionLevel user
ShowInstDetails nevershow
AutoCloseWindow true
Section
  FileOpen $0 "C:\launched.txt" a
  FileWrite $0 "launched$\r$\n"
  FileClose $0
SectionEnd
