#[V3] estaciontierradefV3: hace lo mismo que estaciontierra_V3, pero con la interfaz reorganizada
#     (controles debajo de cada grafica, etiquetas de alarma abajo) y la orbita con la Tierra real
#     y estrellas. Necesita la foto tierra_polo_norte.png en la misma carpeta.
#[V2] PROTOCOLO DE APLICACION (el mismo que en los dos Arduinos)
#  Todos los mensajes son "codigo" o "codigo:datos" y acaban en salto de linea.
#  Python -> Satelite:  1 Iniciar | 2/3 Pausar/Reanudar T/H | 4/5 Pausar/Reanudar distancia
#                       6:ms periodo T/H | 7:ms periodo distancia | 8 barrido | 9:angulo apuntar
#                       10:1 media en el satelite | 10:0 media en tierra
#  Satelite -> Python:  1:T:H | 2:sensor:angulo:distancia | 3:media | 4 fallo sensor T/H
#                       5:sensor fallo sensor de distancia | 6 fallo de comunicacion (lo envia el Arduino de tierra)
#  [V3] Arduino de tierra -> Python:  8 mensaje corrupto (el checksum no cuadraba y se ha descartado)
#  [V3] El checksum lo pone el satelite y lo comprueba el Arduino de tierra: aqui ya llegan los mensajes limpios
#  [V3] Orbita: la posicion se lee por un segundo puerto, el USB del satelite (ver el final del archivo)
#  [V3] Registro de eventos: comandos, alarmas y observaciones se guardan en eventos.txt
import serial
import threading
import time
import math      #[V2] para pasar los angulos del radar a radianes
import winsound
from tkinter import *
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

device = 'COM6'  #COM5 arduino tierra
#[V3] try: si el Arduino de tierra no esta conectado, la interfaz se abre igualmente
#     (mySerial se queda en None y no se recibe ni se envia nada)
try:
    mySerial = serial.Serial(device, 9600)   #inicia la comunicación
except:
    mySerial = None
    print("AVISO: no se ha podido abrir", device, "(Arduino de tierra). La interfaz se abre sin conexion")

#elementos para la grafica
temperaturas = []
humedades = []
eje_x = []
pausas = []        #cada pausa es [segundo en que empieza, segundo en que acaba]
inicio = None      #momento en que se pulsa Iniciar
VENTANA = 60       #segundos que se ven a la vez en la grafica
en_pausa = False   #True mientras el sistema esta en pausa
cortar = False     #True justo tras reanudar: el siguiente dato empieza una linea nueva

#[V2] elementos nuevos para la grafica
medias = []            #media de las ultimas 10 temperaturas
eje_medias = []        #segundo en que se calculo cada media
alarmas_x = []         #segundos en los que ha saltado la alarma de la media
alarmas_y = []         #valor de la media en esos momentos
fallos_sensor = []     #segundos en los que ha llegado un fallo del sensor T/H
fallos_com = []        #segundos en los que ha llegado un fallo de comunicacion

#[V2] radar: una posicion por grado (0 a 360) con la distancia vista en ese angulo
radar = [None] * 361
angulo_actual = None   #hacia donde mira ahora el sensor 1 (el sensor 2 mira 180 grados mas)

#[V2] estado de las alarmas (se muestra en las etiquetas de la ventana)
estado_sensor = "OK"
estado_com = "OK"
estado_media = "OK"
falla1 = False         #falla el sensor de distancia 1?
falla2 = False         #falla el sensor de distancia 2?

#[V2] media de las temperaturas
media_en_satelite = False   #False = se calcula aqui, True = la envia el satelite
limite = 30.0               #limite de la media (lo cambia el usuario)
medias_seguidas = 0         #cuantas medias seguidas superan el limite
cola = [0.0] * 10           #cola circular con las ultimas 10 temperaturas
posicion = 0                #donde se guardara la siguiente temperatura
cantidad = 0                #cuantas temperaturas hay guardadas (maximo 10)

#[V3] REGISTRO DE EVENTOS
#Cada evento es una linea del fichero con tres datos separados por ';':   dia hora;tipo;descripcion
#ejemplo:   2026-11-30 10:45:12;Comando;Pausar distancia
FICHERO_EVENTOS = "eventos.txt"   #fichero de texto donde se guardan los eventos (no se pierden al cerrar)

#registrar_evento: añade un evento al final del fichero de eventos
#parametros: tipo -> "Comando", "Alarma" u "Observacion";  descripcion -> texto que explica el evento
#resultado: no devuelve nada; escribe una linea en el fichero
def registrar_evento (tipo, descripcion):
    momento = time.strftime("%Y-%m-%d %H:%M:%S")             #dia y hora de ahora: 2026-11-30 10:45:12
    fichero = open(FICHERO_EVENTOS, "a", encoding="utf-8")   #"a" = anadir al final, sin borrar lo que habia
    fichero.write(momento + ";" + tipo + ";" + descripcion + "\n")
    fichero.close()

#leer_eventos: lee el fichero y se queda con los eventos que cumplen el filtro
#parametros: tipo -> "Todos" o uno de los tres tipos
#            desde y hasta -> dia y hora entre los que se busca, escritos como AAAA-MM-DD HH:MM:SS
#resultado: devuelve una lista de textos, uno por cada evento encontrado
def leer_eventos (tipo, desde, hasta):
    resultado = []
    try:
        fichero = open(FICHERO_EVENTOS, "r", encoding="utf-8")
    except FileNotFoundError:
        return resultado             #todavia no existe el fichero: no hay eventos
    for linea in fichero:
        trozos = linea.rstrip().split(";", 2)   #como mucho 3 trozos: la descripcion puede llevar ';'
        if len(trozos) == 3:
            momento = trozos[0]
            #las fechas escritas como AAAA-MM-DD HH:MM:SS se pueden comparar como textos:
            #el orden alfabetico es el mismo que el orden en el tiempo
            if (tipo == "Todos" or trozos[1] == tipo) and desde <= momento and momento <= hasta:
                resultado.append(momento + "   " + trozos[1] + "   " + trozos[2])
    fichero.close()
    return resultado

#[V2] guardar_en_cola: guarda una temperatura en la cola circular
#parametros: t -> la temperatura que se quiere guardar
#resultado: no devuelve nada; cambia cola, posicion y cantidad
def guardar_en_cola (t):
    global posicion, cantidad
    cola[posicion] = t
    posicion = posicion + 1
    if posicion == 10:
        posicion = 0       #vuelve al principio y pisa la mas antigua: por eso es circular
    if cantidad < 10:
        cantidad = cantidad + 1

#[V2] calcular_media: calcula la media de las temperaturas guardadas en la cola
#parametros: ninguno
#resultado: devuelve la media (un numero con decimales)
def calcular_media ():
    suma = 0
    for i in range(cantidad):
        suma = suma + cola[i]
    return suma / cantidad

#[V2] nueva_media: guarda una media nueva para la grafica y mira si hay 3 seguidas por encima del limite
#parametros: media -> el valor de la media;  segundos -> momento en que se ha calculado
#resultado: no devuelve nada; si toca, activa la alarma de la media (pitido y estado "ALARMA")
def nueva_media (media, segundos):
    global medias_seguidas, estado_media
    eje_medias.append(segundos)
    medias.append(media)
    print("Media de las ultimas temperaturas:", round(media, 2), "C")
    if media > limite:
        medias_seguidas = medias_seguidas + 1
    else:
        medias_seguidas = 0
    if medias_seguidas >= 3:
        estado_media = "ALARMA"
        alarmas_x.append(segundos)
        alarmas_y.append(media)
        print("ALARMA: 3 medias seguidas por encima del limite de", limite, "C")
        registrar_evento("Alarma", "Temperatura excesiva: media de " + str(round(media, 2)) + " C")   #[V3]
        winsound.Beep(1500, 300)   #alarma media
    else:
        estado_media = "OK"

#recepcion: se pone en marcha al pulsar "Iniciar". Lee sin parar los mensajes que llegan
#           del Arduino de tierra y, segun su codigo, guarda los datos o activa las alarmas
#parametros: ninguno
#resultado: no devuelve nada; rellena las listas de las graficas y los estados de las alarmas
def recepcion ():
    global cortar, angulo_actual, estado_sensor, estado_com, falla1, falla2   #[V2] variables nuevas
    while True:
        if mySerial.in_waiting > 0:
            #lee los datos recibidos del satelite
            linea = mySerial.readline().decode('utf-8').rstrip()
            #[V2] antes aqui se hacia print(linea). Ahora la linea es un codigo ("4", "5:1"...)
            #     que el usuario no entenderia, asi que cada mensaje se escribe explicado mas abajo

            if linea == "4":                       #[V2] antes "Fallo"
                print("ALARMA: fallo del sensor de temperatura y humedad")
                registrar_evento("Alarma", "Fallo del sensor de temperatura y humedad")   #[V3]
                winsound.Beep(1000, 500)   #alarma sensor
                fallos_sensor.append(time.time() - inicio)   #[V2] para marcarlo en la grafica
                estado_sensor = "FALLO"                      #[V2]
            elif linea == "6":                     #[V2] antes "Comunicacion"
                print("ALARMA: fallo de comunicacion con el satelite")
                registrar_evento("Alarma", "Fallo de comunicacion con el satelite")   #[V3]
                winsound.Beep(500, 500)    #alarma comunicacion
                fallos_com.append(time.time() - inicio)      #[V2]
                estado_com = "FALLO"                         #[V2]
            elif linea == "5:1":                   #[V2] falla el sensor de distancia 1
                print("ALARMA: fallo del sensor de distancia 1")
                registrar_evento("Alarma", "Fallo del sensor de distancia 1")   #[V3]
                winsound.Beep(800, 500)
                falla1 = True
            elif linea == "5:2":                   #[V2] falla el sensor de distancia 2
                print("ALARMA: fallo del sensor de distancia 2")
                registrar_evento("Alarma", "Fallo del sensor de distancia 2")   #[V3]
                winsound.Beep(800, 500)
                falla2 = True
            elif linea == "8":                     #[V3] el Arduino de tierra ha descartado un mensaje
                print("AVISO: mensaje corrupto (checksum incorrecto)")
                registrar_evento("Alarma", "Mensaje corrupto")

            #[V2] cualquier mensaje que no sea el 6 viene del satelite: la comunicacion funciona
            if linea != "6":
                estado_com = "OK"

            trozos = linea.split (':')   #separamos los elementos recibidos

            #solo procesamos lineas con formato 1:T:H, y no si estamos en pausa   ([V2] antes T:xx:H:xx)
            if len(trozos) == 3 and trozos[0] == '1' and not en_pausa:
                temperatura = float(trozos[1])
                humedad = float(trozos[2])
                segundos = time.time() - inicio   #segundos desde Iniciar
                print("Temperatura:", temperatura, "C   Humedad:", humedad, "%")   #[V2]

                #primer dato tras una pausa: se mete un nan para cortar la linea
                if cortar:
                    eje_x.append(segundos)
                    temperaturas.append (float('nan'))
                    humedades.append (float('nan'))
                    eje_medias.append(segundos)        #[V2] tambien se corta la linea de la media
                    medias.append(float('nan'))
                    cortar = False

                eje_x.append(segundos)
                temperaturas.append (temperatura)
                humedades.append (humedad)
                estado_sensor = "OK"                   #[V2] el sensor vuelve a funcionar

                #[V2] la temperatura se guarda en la cola; si la media se calcula aqui, se calcula
                guardar_en_cola(temperatura)
                if not media_en_satelite:
                    nueva_media(calcular_media(), segundos)

            #[V2] media calculada en el satelite: 3:media
            elif len(trozos) == 2 and trozos[0] == '3' and media_en_satelite and not en_pausa:
                nueva_media(float(trozos[1]), time.time() - inicio)

            #[V2] distancia: 2:sensor:angulo:distancia
            elif len(trozos) == 4 and trozos[0] == '2':
                sensor = trozos[1]
                angulo = int(trozos[2])
                distancia = float(trozos[3])
                print("Distancia sensor", sensor, "a", angulo, "grados:", distancia, "cm")
                radar[angulo] = distancia
                if sensor == '1':
                    angulo_actual = angulo
                    falla1 = False
                else:
                    falla2 = False

#[V2] color: elige el color de una etiqueta de alarma
#parametros: estado -> el texto del estado ("OK" o cualquier otro)
#resultado: devuelve 'lightgreen' si todo va bien y 'tomato' (rojo) si hay alarma
def color (estado):
    if estado == "OK":
        return 'lightgreen'
    return 'tomato'

#actualizar_grafica: dibuja la grafica de T/H (con su media y sus alarmas), el radar y las
#                    etiquetas de alarma. Se llama a si misma cada segundo
#parametros: ninguno
#resultado: no devuelve nada; redibuja la ventana
def actualizar_grafica ():
    if len(eje_x) > 0:
        ahora = time.time() - inicio
        n = min(len(eje_x), len(temperaturas), len(humedades))
        ax.clear()
        ax.plot(eje_x[:n], temperaturas[:n], label='Temperatura (°C)')
        ax.plot(eje_x[:n], humedades[:n], label='Humedad (%)')

        #[V2] media de las ultimas 10 temperaturas y su limite
        m = min(len(eje_medias), len(medias))
        ax.plot(eje_medias[:m], medias[:m], 'k--', label='Media 10 temp.')
        ax.axhline(limite, color='red', linestyle=':', label='Límite media')
        #[V2] alarmas: cruz roja = alarma de la media, linea roja = fallo sensor, naranja = fallo comunicacion
        a = min(len(alarmas_x), len(alarmas_y))
        if a > 0:
            ax.plot(alarmas_x[:a], alarmas_y[:a], 'rx', markersize=10, label='Alarma media')
        if len(fallos_sensor) > 0:
            ax.vlines(fallos_sensor, 0, 100, color='red', alpha=0.4, label='Fallo sensor')
        if len(fallos_com) > 0:
            ax.vlines(fallos_com, 0, 100, color='orange', alpha=0.4, label='Fallo comunicación')

        #franjas grises donde ha habido una pausa
        for k, p in enumerate(pausas):
            fin = p[1] if p[1] is not None else ahora   #si sigue en pausa, llega hasta ahora
            ax.axvspan(p[0], fin, color='gray', alpha=0.3,
                       label='Pausa' if k == 0 else None)

        #el eje x se desplaza con el tiempo
        ax.set_xlim(max(0, ahora - VENTANA), max(VENTANA, ahora))
        ax.set_xlabel('Tiempo (s)')
        ax.legend(loc='upper left', fontsize=7)   #[V2] letra mas pequena: ahora hay mas elementos
        canvas.draw()

    #[V2] radar: puntos verdes = objetos detectados (hasta 200 cm)
    if inicio is not None:
        ax2.clear()
        ax2.set_ylim(0, 200)
        ax2.set_rticks([50, 100, 150, 200])   #circulos cada 50 cm
        ax2.set_title('Radar (cm)')
        angulos = []
        distancias = []
        for grado in range(361):
            if radar[grado] is not None and radar[grado] <= 200:
                angulos.append(math.radians(grado))
                distancias.append(radar[grado])
        ax2.plot(angulos, distancias, 'g.')
        if angulo_actual is not None:
            r1 = math.radians(angulo_actual)          #haz del sensor 1 (verde)
            r2 = math.radians(angulo_actual + 180)    #haz del sensor 2 (azul)
            ax2.plot([r1, r1], [0, 200], color='green')
            ax2.plot([r2, r2], [0, 200], color='blue')
        canvas2.draw()

        #[V2] etiquetas de alarmas
        if falla1 and falla2:
            estado_distancia = "FALLO S1 y S2"
        elif falla1:
            estado_distancia = "FALLO S1"
        elif falla2:
            estado_distancia = "FALLO S2"
        else:
            estado_distancia = "OK"
        sensorLabel.config(text="Sensor T/H: " + estado_sensor, bg=color(estado_sensor))
        distanciaLabel.config(text="Distancia: " + estado_distancia, bg=color(estado_distancia))
        comLabel.config(text="Comunicación: " + estado_com, bg=color(estado_com))
        mediaLabel.config(text="Media: " + estado_media, bg=color(estado_media))
    window.after(1000, actualizar_grafica)

#interfaz grafica del panel de control
#Las funciones siguientes son las de los botones. Ninguna tiene parametros ni devuelve nada:
#cada una envia su orden al satelite (ver el protocolo al principio del archivo)

#Iniciar: envia la orden 1, apunta el momento de inicio y pone en marcha la recepcion
def Iniciar ():
    global inicio
    inicio = time.time()
    mensaje = "1\n"   #[V2] Iniciar (antes "Iniciar"). El \n marca el final del mensaje
    registrar_evento("Comando", "Iniciar")   #[V3]
    mySerial.write(mensaje.encode('utf-8'))
    threadRecepcion = threading.Thread (target = recepcion)
    threadRecepcion.start()
    IniciarButton.config(state = DISABLED)

#Pausar: envia la orden 2 (pausar T/H) y apunta cuando empieza la pausa
def Pausar ():
    global en_pausa
    mensaje = "2\n"   #[V2] Pausar T/H (antes "Pausar")
    registrar_evento("Comando", "Pausar temperatura y humedad")   #[V3]
    mySerial.write(mensaje.encode('utf-8'))
    #se anota cuando empieza la pausa (solo si no estaba ya en pausa)
    if inicio is not None and not en_pausa:
        en_pausa = True
        pausas.append([time.time() - inicio, None])

#Reanudar: envia la orden 3 (reanudar T/H) y apunta cuando acaba la pausa
def Reanudar ():
    global en_pausa, cortar
    mensaje = "3\n"   #[V2] Reanudar T/H (antes "Reanudar")
    registrar_evento("Comando", "Reanudar temperatura y humedad")   #[V3]
    mySerial.write(mensaje.encode('utf-8'))
    #se anota cuando acaba la pausa (solo si estaba en pausa)
    if en_pausa:
        en_pausa = False
        cortar = True
        pausas[-1][1] = time.time() - inicio

#[V2] PausarDistancia: envia la orden 4 (el satelite deja de enviar distancias)
def PausarDistancia ():
    mensaje = "4\n"
    registrar_evento("Comando", "Pausar distancia")   #[V3]
    mySerial.write(mensaje.encode('utf-8'))

#[V2] ReanudarDistancia: envia la orden 5 (el satelite vuelve a enviar distancias)
def ReanudarDistancia ():
    mensaje = "5\n"
    registrar_evento("Comando", "Reanudar distancia")   #[V3]
    mySerial.write(mensaje.encode('utf-8'))

#[V2] CambiarPeriodoTH: lee los segundos que ha escrito el usuario y envia la orden 6
#     (el usuario escribe segundos y se envian milisegundos)
def CambiarPeriodoTH ():
    segundos = float(periodoTHEntry.get())
    mensaje = "6:" + str(int(segundos * 1000)) + "\n"
    registrar_evento("Comando", "Periodo de T/H: " + str(segundos) + " s")   #[V3]
    mySerial.write(mensaje.encode('utf-8'))

#[V2] CambiarPeriodoDistancia: igual que la anterior, con la orden 7
def CambiarPeriodoDistancia ():
    segundos = float(periodoDistanciaEntry.get())
    mensaje = "7:" + str(int(segundos * 1000)) + "\n"
    registrar_evento("Comando", "Periodo de distancia: " + str(segundos) + " s")   #[V3]
    mySerial.write(mensaje.encode('utf-8'))

#[V2] Barrido: envia la orden 8 (el servo barre toda la zona sin parar)
def Barrido ():
    mensaje = "8\n"
    registrar_evento("Comando", "Modo barrido")   #[V3]
    mySerial.write(mensaje.encode('utf-8'))

#[V2] Apuntar: lee el angulo que ha escrito el usuario y envia la orden 9 (el servo se queda fijo ahi)
def Apuntar ():
    angulo = int(anguloEntry.get())
    mensaje = "9:" + str(angulo) + "\n"
    registrar_evento("Comando", "Apuntar a " + str(angulo) + " grados")   #[V3]
    mySerial.write(mensaje.encode('utf-8'))

#[V2] CambiarMedia: mira que opcion ha elegido el usuario (Tierra o Satelite) y envia la orden 10
def CambiarMedia ():
    global media_en_satelite
    if modoMedia.get() == 1:
        media_en_satelite = True
        mensaje = "10:1\n"
        registrar_evento("Comando", "Media calculada en el satelite")   #[V3]
    else:
        media_en_satelite = False
        mensaje = "10:0\n"
        registrar_evento("Comando", "Media calculada en tierra")   #[V3]
    mySerial.write(mensaje.encode('utf-8'))

#[V2] FijarLimite: lee el limite de la media que ha escrito el usuario y empieza a contar de nuevo
#     (no envia nada al satelite: la alarma de la media se comprueba aqui)
def FijarLimite ():
    global limite, medias_seguidas
    limite = float(limiteEntry.get())
    medias_seguidas = 0

#[V3] AnotarObservacion: guarda como evento lo que ha escrito el usuario en la casilla de observaciones
def AnotarObservacion ():
    texto = observacionEntry.get()
    if texto != "":
        registrar_evento("Observacion", texto)
        observacionEntry.delete(0, END)      #se vacia la casilla para la siguiente observacion

#[V3] VerEventos: abre una ventana para consultar los eventos, filtrados por tipo y por dia/hora
def VerEventos ():
    ventana = Toplevel(window)
    ventana.title("Registro de eventos")

    #fila de arriba: los filtros
    filtros = Frame(ventana)
    filtros.pack(padx=5, pady=5)
    Label(filtros, text="Tipo:").grid(row=0, column=0)
    tipoElegido = StringVar(value="Todos")
    OptionMenu(filtros, tipoElegido, "Todos", "Comando", "Alarma", "Observacion").grid(row=0, column=1)
    Label(filtros, text="Desde:").grid(row=0, column=2)
    desdeEntry = Entry(filtros, width=20)
    desdeEntry.insert(0, time.strftime("%Y-%m-%d") + " 00:00:00")   #por defecto, todo el dia de hoy
    desdeEntry.grid(row=0, column=3)
    Label(filtros, text="Hasta:").grid(row=0, column=4)
    hastaEntry = Entry(filtros, width=20)
    hastaEntry.insert(0, time.strftime("%Y-%m-%d") + " 23:59:59")
    hastaEntry.grid(row=0, column=5)

    #debajo: la lista de eventos, con barra para moverse
    barra = Scrollbar(ventana)
    barra.pack(side=RIGHT, fill=Y)
    lista = Text(ventana, width=90, height=20, yscrollcommand=barra.set)
    lista.pack(fill=BOTH, expand=True)
    barra.config(command=lista.yview)

    #Filtrar: borra la lista y escribe los eventos que cumplen lo que hay en los filtros
    def Filtrar ():
        eventos = leer_eventos(tipoElegido.get(), desdeEntry.get(), hastaEntry.get())
        lista.delete("1.0", END)
        for evento in eventos:
            lista.insert(END, evento + "\n")
        if len(eventos) == 0:
            lista.insert(END, "No hay eventos con ese filtro\n")

    Button(filtros, text="Filtrar", command=Filtrar).grid(row=0, column=6, padx=5)
    Filtrar()      #al abrir la ventana ya se ven los eventos de hoy

window = Tk()
window.configure(bg="lightblue")
window.geometry("1500x800")   #[V2] ventana mas grande (antes 600x500)   [V3] mas ancha y mas alta: orbita y controles bajo cada grafica
window.rowconfigure(2, weight=1)      #[V3] solo crece la fila de las graficas (antes crecian la del titulo y la de los botones)
window.columnconfigure(0, weight=1)
window.columnconfigure(1, weight=1)
window.columnconfigure(2, weight=1)
window.columnconfigure(3, weight=1)   #[V2] columna para el radar
window.columnconfigure(4, weight=1)   #[V3] columna para la orbita

tituloLabel = Label(window, text = "Panel de control versión 3", bg='lightblue',font=("Courier", 20))   #[V3] titulo
tituloLabel.grid(row=0, column=0, columnspan=5, padx=5, pady=5, sticky=N + S + E + W)

#[V3] Iniciar pone en marcha todo, asi que va solo, centrado debajo del titulo
IniciarButton = Button(window, text="Iniciar", bg='darkgreen', fg="white", command=Iniciar)
IniciarButton.grid(row=1, column=0, columnspan=5, padx=5, pady=5, ipadx=80, ipady=6)

#grafica incrustada en la ventana
fig = Figure(figsize=(5, 3))
ax = fig.add_subplot(111)
canvas = FigureCanvasTkAgg(fig, master=window)
canvas.get_tk_widget().grid(row=2, column=0, columnspan=3, padx=5, pady=5, sticky=N + S + E + W)

#[V2] radar incrustado a la derecha de la grafica
fig2 = Figure(figsize=(3, 3))
fig2.subplots_adjust(top=0.82, bottom=0.08)   #deja sitio para el titulo
ax2 = fig2.add_subplot(111, projection='polar')
canvas2 = FigureCanvasTkAgg(fig2, master=window)
canvas2.get_tk_widget().grid(row=2, column=3, padx=5, pady=5, sticky=N + S + E + W)

#[V3] CONTROLES DEBAJO DE CADA GRAFICA: un recuadro con titulo por grafica
#[V3] recuadro de temperatura y humedad (debajo de la grafica de T/H)
controles = LabelFrame(window, text="Temperatura y humedad", bg='lightblue')
controles.grid(row=3, column=0, columnspan=3, padx=5, pady=5, sticky=N)

PausarButton = Button(controles, text="Pausar T/H", bg='red', fg="white", command=Pausar)   #[V2] texto (antes "Pausar")
PausarButton.grid(row=0, column=0, padx=5, pady=3, sticky=E + W)

ReanudarButton = Button(controles, text="Reanudar T/H", bg='orange', fg="white", command=Reanudar)   #[V2] texto (antes "Reanudar")
ReanudarButton.grid(row=0, column=1, columnspan=2, padx=5, pady=3, sticky=E + W)

Label(controles, text="Periodo T/H (s, mínimo 1):", bg='lightblue').grid(row=1, column=0, padx=5, sticky=E)
periodoTHEntry = Entry(controles, width=6)
periodoTHEntry.insert(0, "3")        #el periodo con el que arranca el satelite
periodoTHEntry.grid(row=1, column=1)
Button(controles, text="Cambiar", command=CambiarPeriodoTH).grid(row=1, column=2, padx=5, pady=3, sticky=E + W)

Label(controles, text="Límite media (°C):", bg='lightblue').grid(row=2, column=0, padx=5, sticky=E)
limiteEntry = Entry(controles, width=6)
limiteEntry.insert(0, "30")          #el limite con el que arranca el programa
limiteEntry.grid(row=2, column=1)
Button(controles, text="Fijar", command=FijarLimite).grid(row=2, column=2, padx=5, pady=3, sticky=E + W)

Label(controles, text="Media calculada en:", bg='lightblue').grid(row=3, column=0, padx=5, sticky=E)
modoMedia = IntVar(value=0)
Radiobutton(controles, text="Tierra", variable=modoMedia, value=0, bg='lightblue', command=CambiarMedia).grid(row=3, column=1, sticky=W)
Radiobutton(controles, text="Satélite", variable=modoMedia, value=1, bg='lightblue', command=CambiarMedia).grid(row=3, column=2, sticky=W)

#[V3] recuadro de distancia (debajo del radar)
controlesDistancia = LabelFrame(window, text="Distancia (radar)", bg='lightblue')
controlesDistancia.grid(row=3, column=3, padx=5, pady=5, sticky=N)

Button(controlesDistancia, text="Pausar distancia", bg='red', fg="white", command=PausarDistancia).grid(row=0, column=0, padx=5, pady=3, sticky=E + W)
Button(controlesDistancia, text="Reanudar distancia", bg='orange', fg="white", command=ReanudarDistancia).grid(row=0, column=1, columnspan=2, padx=5, pady=3, sticky=E + W)

Label(controlesDistancia, text="Periodo distancia (s, mínimo 0.15):", bg='lightblue').grid(row=1, column=0, padx=5, sticky=E)
periodoDistanciaEntry = Entry(controlesDistancia, width=6)
periodoDistanciaEntry.insert(0, "0.2")   #el periodo con el que arranca el satelite
periodoDistanciaEntry.grid(row=1, column=1)
Button(controlesDistancia, text="Cambiar", command=CambiarPeriodoDistancia).grid(row=1, column=2, padx=5, pady=3, sticky=E + W)

Label(controlesDistancia, text="Ángulo (0-180):", bg='lightblue').grid(row=2, column=0, padx=5, sticky=E)
anguloEntry = Entry(controlesDistancia, width=6)
anguloEntry.insert(0, "90")          #valor de ejemplo, para que se vea que hay que escribir
anguloEntry.grid(row=2, column=1)
Button(controlesDistancia, text="Apuntar", command=Apuntar).grid(row=2, column=2, padx=5, pady=3, sticky=E + W)

Button(controlesDistancia, text="Modo barrido", bg='purple', fg="white", command=Barrido).grid(row=3, column=0, columnspan=3, padx=5, pady=3, sticky=E + W)

#[V3] recuadro del registro de eventos (debajo de la orbita, que no tiene controles)
controlesEventos = LabelFrame(window, text="Registro de eventos", bg='lightblue')
controlesEventos.grid(row=3, column=4, padx=5, pady=5, sticky=N)

Label(controlesEventos, text="Observación:", bg='lightblue').grid(row=0, column=0, columnspan=2, padx=5, sticky=W)
observacionEntry = Entry(controlesEventos, width=45)
observacionEntry.grid(row=1, column=0, columnspan=2, padx=5, pady=3)
Button(controlesEventos, text="Anotar", command=AnotarObservacion).grid(row=2, column=0, padx=5, pady=3, sticky=E + W)
Button(controlesEventos, text="Ver eventos", command=VerEventos).grid(row=2, column=1, padx=5, pady=3, sticky=E + W)

#[V2] etiquetas de alarmas (verde = OK, rojo = alarma)
#[V3] abajo del todo, en un marco propio para que las cuatro tengan el mismo ancho y queden centradas
etiquetas = Frame(window, bg='lightblue')
etiquetas.grid(row=4, column=0, columnspan=5, padx=5, pady=10)
sensorLabel = Label(etiquetas, text="Sensor T/H: -", width=35)
sensorLabel.grid(row=0, column=0, padx=15)
mediaLabel = Label(etiquetas, text="Media: -", width=35)
mediaLabel.grid(row=0, column=1, padx=15)
distanciaLabel = Label(etiquetas, text="Distancia: -", width=35)
distanciaLabel.grid(row=0, column=2, padx=15)
comLabel = Label(etiquetas, text="Comunicación: -", width=35)
comLabel.grid(row=0, column=3, padx=15)

#[V3] ORBITA DEL SATELITE ---------------------------------------------------------------
#Codigo del enunciado adaptado a esta ventana. En esta primera version la posicion NO llega
#por radio: se lee directamente del cable USB del satelite, que escribe una linea por segundo.
#La grafica va incrustada en la ventana principal, en la columna 4 (a la derecha del radar)
#con el formato   Time: 90.00 s | Position: (X: 6735818.67 m, Y: 689338.73 m, Z: 0.00 m)
import re
from matplotlib.patches import Circle
import random                       #[V3] para colocar las estrellas
import os                           #[V3] para encontrar la foto de la Tierra
import matplotlib.image as mpimg    #[V3] para leer la foto de la Tierra

deviceSatelite = 'COM3'   #puerto USB del Arduino SATELITE (miralo en el IDE de Arduino y cambialo aqui)
#[V3] try: si el satelite no esta conectado por USB, la interfaz se abre igualmente (sin orbita)
try:
    serSatelite = serial.Serial(deviceSatelite, 9600, timeout=1)
except:
    serSatelite = None
    print("AVISO: no se ha podido abrir", deviceSatelite, "(USB del satelite). La orbita no se recibira")

# Expresión regular para extraer las coordenadas X, Y y Z de la entrada
regex = re.compile(r"Position: \(X: ([\d\.-]+) m, Y: ([\d\.-]+) m, Z: ([\d\.-]+) m\)")

# Inicializar listas para almacenar las coordenadas X e Y para la representación gráfica
x_vals = []
y_vals = []
z_orbita = 0       #ultima coordenada Z recibida

# Constants
R_EARTH = 6371000  # Radio de la Tierra en metros

#recepcion_orbita: lee sin parar las lineas que escribe el satelite por su USB y guarda la posicion
#parametros: ninguno
#resultado: no devuelve nada; rellena x_vals e y_vals y actualiza z_orbita
def recepcion_orbita ():
    global z_orbita
    while True:
        line = serSatelite.readline().decode('utf-8', errors='ignore').rstrip()
        # Search for the line containing the satellite's position
        match = regex.search(line)
        if match:
            x = float(match.group(1))
            y = float(match.group(2))
            z = float(match.group(3))
            print(f"X: {x}, Y: {y}, Z: {z}")
            # Append the new position to the lists
            x_vals.append(x)
            y_vals.append(y)
            z_orbita = z

# Configurar el gráfico (incrustado en la ventana principal, a la derecha del radar)
figOrbita = Figure(figsize=(3.5, 3))
figOrbita.subplots_adjust(left=0.2, bottom=0.17, top=0.88)   #deja sitio para los numeros de los ejes y el titulo

#[V3] ESPACIO: fondo negro con estrellas por TODO el fondo de la grafica
figOrbita.patch.set_facecolor('black')
fondo = figOrbita.add_axes([0, 0, 1, 1], zorder=0)   #unos ejes "de fondo" que ocupan toda la figura
fondo.axis('off')                                    #sin numeros ni bordes: solo sirven para pintar las estrellas
fondo.set_xlim(0, 1)
fondo.set_ylim(0, 1)
random.seed(7)                             #semilla fija: las estrellas salen siempre en el mismo sitio
estrellas_x = []
estrellas_y = []
estrellas_tam = []
for i in range(250):
    estrellas_x.append(random.random())    #posicion entre 0 y 1 (en proporcion a la figura)
    estrellas_y.append(random.random())
    estrellas_tam.append(random.choice([0.3, 0.5, 1, 1, 2, 4]))   #la mayoria pequenas, alguna mas brillante
fondo.scatter(estrellas_x, estrellas_y, s=estrellas_tam, color='white', alpha=0.8)

axOrbita = figOrbita.add_subplot(111, zorder=1)   #[V3] la grafica de la orbita va por delante de las estrellas
axOrbita.set_facecolor('none')                    #[V3] fondo transparente: se ven las estrellas de detras
orbit_plot, = axOrbita.plot([], [], 'o-', color='cyan', label='Satellite Orbit', markersize=2, zorder=3)  #[V3] cian para verse sobre el negro
last_point_plot = axOrbita.scatter([], [], color='red', s=50, label='Last Point', zorder=4)  # Scatter plot for the last point

#[V3] ESPACIO: foto de la Tierra vista desde el polo norte (sale del mapa de la Tierra que trae GMAT)
#la foto tiene que estar en la misma carpeta que este programa (version 3 cc)
rutaTierra = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tierra_polo_norte.png")
try:
    imagenTierra = mpimg.imread(rutaTierra)
    axOrbita.imshow(imagenTierra, extent=[-R_EARTH, R_EARTH, -R_EARTH, R_EARTH], zorder=2)   #la foto ocupa justo el radio de la Tierra
except:
    print("AVISO: no se encuentra la foto de la Tierra:", rutaTierra)

# Dibuja la superficie de la Tierra como un círculo
earth_circle = Circle((0, 0), R_EARTH, color='lightblue', fill=False, label='Earth Surface', zorder=2)   #[V3] borde azul claro (la atmosfera)
axOrbita.add_artist(earth_circle)

# Establecer los límites iniciales del gráfico
axOrbita.set_xlim(-7e6, 7e6)
axOrbita.set_ylim(-7e6, 7e6)
axOrbita.set_aspect('equal', 'box')
axOrbita.set_xlabel('X (meters)', color='white')
axOrbita.set_ylabel('Y (meters)', color='white')
axOrbita.set_title('Órbita (vista desde el polo norte)', fontsize=9, color='white')   #titulo mas corto: la grafica es pequena
axOrbita.grid(True, color='gray', alpha=0.3)          #[V3] cuadricula muy suave para que no tape las estrellas
axOrbita.tick_params(colors='white')                  #[V3] numeros de los ejes en blanco
axOrbita.xaxis.get_offset_text().set_color('white')   #[V3] el "1e6" de los ejes tambien en blanco
axOrbita.yaxis.get_offset_text().set_color('white')
for borde in axOrbita.spines.values():
    borde.set_color('white')
leyenda = axOrbita.legend(loc='upper right', fontsize=6, facecolor='black', edgecolor='white')
for texto in leyenda.get_texts():
    texto.set_color('white')
canvasOrbita = FigureCanvasTkAgg(figOrbita, master=window)
canvasOrbita.get_tk_widget().grid(row=2, column=4, padx=5, pady=5, sticky=N + S + E + W)

#[V3] draw_earth_slice: dibuja el corte de la Tierra a la altura Z del satelite
#parametros: z -> coordenada Z del satelite (m). En esta orbita ecuatorial siempre es 0
#resultado: devuelve el circulo (discontinuo) que hay que anadir a la grafica
# Función para dibujar una sección de la Tierra a una coordenada Z determinada
def draw_earth_slice(z):
    slice_radius = (R_EARTH**2 - z**2)**0.5 if abs(z) <= R_EARTH else 0
    earth_slice = Circle((0, 0), slice_radius, color='orange', fill=False, linestyle='--', label='Earth Slice at Z', zorder=2)
    return earth_slice

# Inicializar el corte de la Tierra
earth_slice = draw_earth_slice(0)
axOrbita.add_artist(earth_slice)

#actualizar_orbita: redibuja la orbita con las posiciones recibidas. Se llama a si misma cada segundo
#parametros: ninguno
#resultado: no devuelve nada; redibuja la ventana de la orbita
def actualizar_orbita ():
    global earth_slice
    n = min(len(x_vals), len(y_vals))
    if n > 0:
        x = x_vals[n - 1]
        y = y_vals[n - 1]
        # Update the plot
        orbit_plot.set_data(x_vals[:n], y_vals[:n])
        last_point_plot.set_offsets([[x, y]])  # Update the last point

        # Remove the old Earth's slice and add the new one
        earth_slice.remove()
        earth_slice = draw_earth_slice(z_orbita)
        axOrbita.add_artist(earth_slice)

        # Check if the new point is outside the current limits and update limits if necessary
        xlim = axOrbita.get_xlim()
        ylim = axOrbita.get_ylim()
        if abs(x) > max(abs(xlim[0]), abs(xlim[1])) or abs(y) > max(abs(ylim[0]), abs(ylim[1])):
            new_xlim = max(abs(xlim[0]), abs(xlim[1]), abs(x)) * 1.1
            new_ylim = max(abs(ylim[0]), abs(ylim[1]), abs(y)) * 1.1
            axOrbita.set_xlim(-new_xlim, new_xlim)
            axOrbita.set_ylim(-new_ylim, new_ylim)

        canvasOrbita.draw()
    window.after(1000, actualizar_orbita)

#[V3] la orbita se lee en su propio hilo, y se redibuja cada segundo desde el principio (sin pulsar Iniciar)
#[V3] el hilo de la orbita solo se pone en marcha si se ha podido abrir el puerto del satelite
if serSatelite is not None:
    threadOrbita = threading.Thread (target = recepcion_orbita, daemon = True)
    threadOrbita.start()
actualizar_orbita()
#[V3] FIN DE LA ORBITA ------------------------------------------------------------------

actualizar_grafica()
window.mainloop()