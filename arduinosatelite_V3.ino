// [V3] arduinosatelitedefV3: hace lo mismo que arduinosatelite_V3, pero con el loop repartido en
//      funciones, una por tarea (como nos sugirio el profesor).

/* [V2] PROTOCOLO DE APLICACION
   Todos los mensajes son "codigo" o "codigo:datos" y acaban en salto de linea.
   El codigo es un numero que dice de que tipo es el mensaje.

   Tierra -> Satelite (ordenes)
     1            Iniciar
     2 / 3        Pausar / Reanudar temperatura y humedad (T/H)
     4 / 5        Pausar / Reanudar distancia
     6:ms         Nuevo periodo de T/H, en milisegundos        (ejemplo: 6:5000)
     7:ms         Nuevo periodo de distancia, en milisegundos  (ejemplo: 7:500)
     8            Modo barrido (el servo va y viene sin parar)
     9:angulo     Apuntar a un angulo fijo, de 0 a 180         (ejemplo: 9:90)
     10:1 / 10:0  La media se calcula en el satelite / en tierra

   Satelite -> Tierra
     1:T:H        Temperatura y humedad                        (ejemplo: 1:23.50:45.00)
     2:s:angulo:d Distancia d (cm) del sensor s (1 o 2) mirando a ese angulo
                  (ejemplo: 2:1:45:23.50). El sensor 2 envia su angulo + 180
     3:media      Media de las 10 ultimas temperaturas (solo si se calcula aqui)
     4            Fallo del sensor de T/H
     5:s          Fallo del sensor de distancia s (1 o 2)
     7            Latido (el satelite sigue vivo)

   Arduino de tierra -> Python
     6            Fallo de comunicacion con el satelite
     8            [V3] Mensaje corrupto (el checksum no cuadra): se ha descartado

   [V3] CHECKSUM: cada mensaje Satelite -> Tierra se envia como  mensaje*checksum
        El checksum es la suma de los bytes (caracteres) del mensaje, quedandonos con
        un solo byte (suma % 256).                    (ejemplo: 1:23.50:45.00*148)
        El Arduino de tierra lo vuelve a calcular y, si no coincide, descarta el mensaje.
   [V3] ORBITA: el satelite simula su posicion y la escribe una vez por segundo por su
        cable USB (Serial, no por radio) con el formato
        Time: 90.00 s | Position: (X: 6735818.67 m, Y: 689338.73 m, Z: 0.00 m)
   [V3] RADIO LORA: los modulos LoRa van en los mismos pines 10 (RX) y 11 (TX) que el cable,
        asi que el programa no cambia (SoftwareSerial funciona igual)
*/
#include <DHT.h>
#include <SoftwareSerial.h>
#include <Servo.h>   //[V2] libreria del servomotor
SoftwareSerial mySerial(10, 11); //RX, TX
#define DHTPIN 2
#define DHTTYPE DHT11
DHT dht(DHTPIN, DHTTYPE);
const int led = 7; //LED en el pin 7 (verde)
bool stateled = LOW;
bool enviarDatos = false;
long ultimoEnvio = 0;
long intervalo = 3000;   //Tiempo entre dato y dato ([V2] ya no es const: se puede cambiar desde tierra)
long inicioLed = 0;
bool iniciado = false;
const long intervalolatido = 2000;   //un latido cada 2 s (menos que el timeout de tierra)
long ultimolatido = 0;               //cuando se envio el ultimo latido

//variables para la alarma
bool esperandoTimeout = false;  //se esta esperando el tiempo para que se arregle el error? false -> no se esta esperando
long nextTimeoutHT;  //tiempo que se le da para arreglar el error de recopilacion de datos

//[V2] variables para los dos sensores de distancia (montados de espaldas sobre el servo)
const int trigPin1 = 5;   //sensor 1
const int echoPin1 = 6;
const int trigPin2 = 3;   //sensor 2 (mira al lado contrario que el sensor 1)
const int echoPin2 = 4;
const int servoPin = 9;
Servo servo;
bool enviarDistancia = false;      //se envian datos de distancia?
long ultimaDistancia = 0;          //cuando se hizo la ultima medida
long intervaloDistancia = 200;     //tiempo entre medida y medida
int angulo = 0;                    //angulo del servo (0-180)
int paso = 5;                      //grados que avanza el servo en cada medida
bool barrido = true;               //true = el servo barre, false = apunta a un angulo fijo

//[V2] alarma de los sensores de distancia (igual que la del sensor T/H)
bool esperandoTimeoutD1 = false;
long nextTimeoutD1;
bool esperandoTimeoutD2 = false;
long nextTimeoutD2;

//[V2] cola circular con las ultimas 10 temperaturas, para calcular la media
float cola[10];
int posicion = 0;        //donde se guardara la siguiente temperatura
int cantidad = 0;        //cuantas temperaturas hay guardadas (maximo 10)
bool mediaEnSatelite = false;   //true = la media se calcula aqui, false = en tierra

//[V3] ORBITA: constantes y variables del simulador de orbita del enunciado (apartado 6.2)
// Constants
const double G = 6.67430e-11;  // Gravitational constant (m^3 kg^-1 s^-2)
const double M = 5.97219e24;   // Mass of Earth (kg)
const double R_EARTH = 6371000;  // Radius of Earth (meters)
const double ALTITUDE = 400000;  // Altitude of satellite above Earth's surface (meters)
const double EARTH_ROTATION_RATE = 7.2921159e-5;  // Earth's rotational rate (radians/second)
const unsigned long MILLIS_BETWEEN_UPDATES = 1000; // Time in milliseconds between each orbit simulation update
const double  TIME_COMPRESSION = 90.0; // Time compression factor (90x)

// Variables
unsigned long nextUpdate; // Time in milliseconds when the next orbit simulation update should occur
double real_orbital_period;  // Real orbital period of the satellite (seconds)
double r;  // Total distance from Earth's center to satellite (meters)

//[V3] checksum: calcula el checksum de un mensaje
//parametros: cadena -> el mensaje (sin el checksum)
//resultado: la suma de los codigos de todos sus caracteres, reducida a un byte (0-255)
int checksum (String cadena) {
    int suma = 0;
    int i = 0;
    while (cadena[i] != '\0') {
        suma = suma + (unsigned char) cadena[i];
        i = i + 1;
    }
    return suma % 256;
}

//[V3] checkchecksum: comprueba si un mensaje tiene el checksum que le corresponde
//parametros: cadena -> el mensaje;  valor -> el checksum que ha llegado con el
//resultado: 0 si coinciden (mensaje correcto), -1 si no coinciden (mensaje alterado)
//(en el satelite no se usa: los mensajes se comprueban en el Arduino de tierra)
int checkchecksum (String cadena, int valor) {
    if (checksum (cadena) == valor)
        return 0;
    else
        return -1;
}

//[V3] enviar: envia un mensaje a tierra con su checksum detras ->  mensaje*checksum
//parametros: mensaje -> el mensaje del protocolo, por ejemplo "1:23.50:45.00"
//resultado: ninguno. Antes (V2) cada mensaje se enviaba con mySerial.println;
//           ahora todos los envios a tierra pasan por esta funcion
void enviar (String mensaje) {
    int valor = checksum (mensaje);       //el checksum se calcula con el mensaje bueno
    //PRUEBA: quita las dos barras de la linea siguiente para alterar los mensajes de temperatura
    //if (mensaje[0] == '1') mensaje[0] = 'X';
    mySerial.print (mensaje);
    mySerial.print ("*");
    mySerial.println (valor);
}

//[V2] medirDistancia: mide la distancia con un sensor HC-SR04
//parametros: trig y echo -> pines a los que esta conectado el sensor
//resultado: la distancia en cm; 999 si no hay ningun objeto al alcance;
//           -1 si el sensor no contesta (desconectado o roto)
float medirDistancia(int trig, int echo){
  digitalWrite(trig, LOW);
  delayMicroseconds(2);
  digitalWrite(trig, HIGH);      //pulso de 10 microsegundos: el sensor lanza el ultrasonido
  delayMicroseconds(10);
  digitalWrite(trig, LOW);
  long duracion = pulseIn(echo, HIGH, 40000);   //tiempo que tarda el eco (espera como mucho 40 ms)
  if (duracion == 0){
    //no se ha podido medir el eco. Hay dos motivos posibles:
    if (digitalRead(echo) == HIGH){
      return 999;                //el sensor ha contestado pero el eco no acaba: funciona, y no hay nada cerca
    }
    return -1;                   //el sensor no ha contestado: esta desconectado o roto
  }
  return duracion * 0.0343 / 2;  //velocidad del sonido (cm/us); se divide entre 2 porque va y vuelve
}

//[V2] moverServo: lleva el servo a un angulo y despues lo "suelta"
//parametros: grados -> angulo al que tiene que ir (0-180)
//            espera -> milisegundos que se le dan para llegar
//resultado: ninguno
//Por que se suelta (detach): mientras el Arduino envia datos por SoftwareSerial no puede
//atender al servo, y el servo da tirones. Si solo lo conectamos el rato que se mueve y
//luego lo soltamos, los envios de datos ya no le afectan y se queda quieto donde esta.
void moverServo(int grados, int espera){
  servo.attach(servoPin);
  servo.write(grados);
  delay(espera);
  servo.detach();
}

//[V3] simulate_orbit: calcula la posicion del satelite en una orbita circular y la escribe
//     por el USB (Serial) con el formato  Time: ... s | Position: (X: ... m, Y: ... m, Z: ... m)
//parametros: millis -> tiempo desde que se encendio el Arduino (ms)
//            inclination -> inclinacion de la orbita (radianes). Usamos 0 = orbita ecuatorial
//            ecef -> 1 = tener en cuenta la rotacion de la Tierra, 0 = no. Usamos 0
//resultado: ninguno
void simulate_orbit(unsigned long millis, double inclination, int ecef) {
    double time = (millis / 1000) * TIME_COMPRESSION;  // Real orbital time
    double angle = 2 * PI * (time / real_orbital_period);  // Angle in radians
    double x = r * cos(angle);  // X-coordinate (meters)
    double y = r * sin(angle) * cos(inclination);  // Y-coordinate (meters)
    double z = r * sin(angle) * sin(inclination);  // Z-coordinate (meters)

    if (ecef) {
        double theta = EARTH_ROTATION_RATE * time;
        double x_ecef = x * cos(theta) - y * sin(theta);
        double y_ecef = x * sin(theta) + y * cos(theta);
        x = x_ecef;
        y = y_ecef;
    }

    // Send the data to the serial port
    Serial.print("Time: ");
    Serial.print(time);
    Serial.print(" s | Position: (X: ");
    Serial.print(x);
    Serial.print(" m, Y: ");
    Serial.print(y);
    Serial.print(" m, Z: ");
    Serial.print(z);
    Serial.println(" m)");
}

//[V3] ===================== FUNCIONES DEL LOOP =====================
//[V3] Lo que antes estaba todo seguido dentro del loop ahora esta repartido en funciones.
//     Cada funcion hace UNA tarea. El codigo de dentro es el mismo de antes.
//     Las funciones pequenas van antes que las que las usan.

//[V3] enviarLatido: cada 2 segundos envia el latido (codigo 7) para que tierra sepa que seguimos vivos
//parametros: ninguno.  resultado: ninguno
void enviarLatido(){
  if (millis() - ultimolatido >= intervalolatido){
    ultimolatido = millis();
    enviar("7");
  }
}

//[V3] ejecutarOrden: hace lo que pide una orden de tierra (ver el protocolo al principio)
//parametros: codigo -> numero de la orden;  valor -> el numero que va detras de los ':' (0 si no hay)
//resultado: ninguno
void ejecutarOrden(int codigo, long valor){
  if (codigo == 1 && !iniciado){           //Iniciar
    iniciado = true;
    enviarDatos = true;
    enviarDistancia = true;
    ultimoEnvio = millis() - intervalo;
  }else if (codigo == 2 && iniciado){      //Pausar T/H
    enviarDatos = false;
  }else if (codigo == 3 && iniciado){      //Reanudar T/H
    enviarDatos = true;
    ultimoEnvio = millis() - intervalo;    //envia un dato enseguida
  }else if (codigo == 4 && iniciado){      //Pausar distancia
    enviarDistancia = false;
    esperandoTimeoutD1 = false;            //al pausar ya no se leen los sensores: se quitan sus alarmas
    esperandoTimeoutD2 = false;
  }else if (codigo == 5 && iniciado){      //Reanudar distancia
    enviarDistancia = true;
  }else if (codigo == 6 && valor >= 1000){ //periodo T/H (el DHT11 necesita 1 s como minimo)
    intervalo = valor;
  }else if (codigo == 7 && valor >= 150){  //periodo distancia (minimo 150 ms: son dos medidas)
    intervaloDistancia = valor;
  }else if (codigo == 8){                  //modo barrido
    barrido = true;
  }else if (codigo == 9 && valor >= 0 && valor <= 180){   //apuntar a un angulo fijo
    barrido = false;
    angulo = valor;
    moverServo(angulo, 500);               //medio segundo: puede tener que girar hasta 180 grados
  }else if (codigo == 10){                 //donde se calcula la media
    if (valor == 1){
      mediaEnSatelite = true;
    }else{
      mediaEnSatelite = false;
    }
  }
}

//[V3] atenderOrdenes: si ha llegado una orden de tierra, la lee, separa el codigo y el valor
//     y se la pasa a ejecutarOrden
//parametros: ninguno.  resultado: ninguno
void atenderOrdenes(){
  if (mySerial.available()){
    String orden = mySerial.readStringUntil('\n');   //un mensaje cada vez
    orden.trim();                                    //quita el \r

    //la orden es "codigo" o "codigo:valor". Se separan las dos partes
    int codigo = orden.toInt();              //toInt lee el numero hasta los ':' -> "9:45" da 9
    long valor = 0;
    int separador = orden.indexOf(':');      //posicion de los ':' (-1 si no hay)
    if (separador != -1){
      valor = orden.substring(separador + 1).toInt();   //lo que va detras de los ':' -> "9:45" da 45
    }
    ejecutarOrden(codigo, valor);
  }
}

//[V3] guardarEnCola: guarda una temperatura en la cola circular de 10
//parametros: t -> la temperatura.  resultado: ninguno (cambia cola, posicion y cantidad)
void guardarEnCola(float t){
  cola[posicion] = t;
  posicion = posicion + 1;
  if (posicion == 10){
    posicion = 0;          //vuelve al principio y pisa la mas antigua: por eso es circular
  }
  if (cantidad < 10){
    cantidad = cantidad + 1;
  }
}

//[V3] calcularMedia: calcula la media de las temperaturas que hay en la cola
//parametros: ninguno.  resultado: la media
float calcularMedia(){
  float suma = 0;
  for (int i = 0; i < cantidad; i++){
    suma = suma + cola[i];
  }
  return suma / cantidad;
}

//[V3] encenderLed: enciende el LED verde al enviar datos y apunta cuando se ha encendido
//parametros: ninguno.  resultado: ninguno
void encenderLed(){
  digitalWrite(led, HIGH);
  stateled = HIGH;
  inicioLed = millis();
}

//[V3] leerTemperaturaHumedad: cada "intervalo" lee el DHT11. Si la lectura es buena, la envia,
//     la guarda en la cola y (si toca) envia la media. Si es mala, empieza a contar el margen de error
//parametros: ninguno.  resultado: ninguno
void leerTemperaturaHumedad(){
  if (iniciado && millis() - ultimoEnvio >= intervalo){
    ultimoEnvio = millis();
    float h = dht.readHumidity();
    float t = dht.readTemperature();

    if (isnan(h) || isnan(t)){
      //la lectura no es correcta: se empieza a contar el tiempo de margen
      if (!esperandoTimeout){
        esperandoTimeout = true;
        nextTimeoutHT = millis() + 5000; //5 segundos para arreglar el error
      }
    }else{
      esperandoTimeout = false;
      if (enviarDatos){
        enviar(String("1:") + String(t) + ":" + String(h));
        guardarEnCola(t);
        if (mediaEnSatelite){
          enviar(String("3:") + String(calcularMedia()));
        }
        encenderLed();
      }
    }
  }
}

//[V3] apagarLed: apaga el LED verde cuando lleva 200 ms encendido
//parametros: ninguno.  resultado: ninguno
void apagarLed(){
  if (stateled && millis() - inicioLed >= 200){
    digitalWrite(led, LOW);
    stateled = LOW;
  }
}

//[V3] avisarFalloTH: si el DHT11 lleva 5 s sin dar una lectura buena, avisa a tierra (codigo 4)
//     y vuelve a avisar cada 4 s mientras siga fallando
//parametros: ninguno.  resultado: ninguno
void avisarFalloTH(){
  if (esperandoTimeout && (millis() >= nextTimeoutHT)){
    enviar("4");
    nextTimeoutHT = millis() + 4000;
  }
}

//[V3] medirSensor1: mide con el sensor 1 (mira hacia 'angulo') y envia la distancia.
//     Si no contesta, empieza a contar 1 segundo de margen
//parametros: ninguno.  resultado: ninguno
void medirSensor1(){
  float d1 = medirDistancia(trigPin1, echoPin1);
  if (d1 < 0){
    if (!esperandoTimeoutD1){
      esperandoTimeoutD1 = true;
      nextTimeoutD1 = millis() + 1000;
    }
  }else{
    esperandoTimeoutD1 = false;
    enviar(String("2:1:") + String(angulo) + ":" + String(d1));
  }
}

//[V3] medirSensor2: igual que medirSensor1 pero con el sensor 2, que mira al lado
//     contrario: por eso su angulo es angulo + 180
//parametros: ninguno.  resultado: ninguno
void medirSensor2(){
  float d2 = medirDistancia(trigPin2, echoPin2);
  if (d2 < 0){
    if (!esperandoTimeoutD2){
      esperandoTimeoutD2 = true;
      nextTimeoutD2 = millis() + 1000;
    }
  }else{
    esperandoTimeoutD2 = false;
    enviar(String("2:2:") + String(angulo + 180) + ":" + String(d2));
  }
}

//[V3] avanzarBarrido: mueve el servo 5 grados; al llegar a 0 o a 180 cambia de sentido
//parametros: ninguno.  resultado: ninguno
void avanzarBarrido(){
  angulo = angulo + paso;
  if (angulo >= 180){        //ha llegado al final: da la vuelta
    angulo = 180;
    paso = -5;
  }
  if (angulo <= 0){          //ha llegado al principio: da la vuelta
    angulo = 0;
    paso = 5;
  }
  moverServo(angulo, 150);   //150 ms: tiempo de sobra para avanzar 5 grados
}

//[V3] leerDistancias: cada "intervaloDistancia" mide con los dos sensores y, si esta en
//     modo barrido, mueve el servo al siguiente angulo
//parametros: ninguno.  resultado: ninguno
void leerDistancias(){
  if (iniciado && enviarDistancia && millis() - ultimaDistancia >= intervaloDistancia){
    ultimaDistancia = millis();
    medirSensor1();
    medirSensor2();
    if (barrido){
      avanzarBarrido();
    }
  }
}

//[V3] avisarFallosDistancia: si un sensor de distancia sigue sin funcionar, avisa a tierra
//     (5:1 o 5:2) cada 2 segundos
//parametros: ninguno.  resultado: ninguno
void avisarFallosDistancia(){
  if (esperandoTimeoutD1 && (millis() >= nextTimeoutD1)){
    enviar("5:1");
    nextTimeoutD1 = millis() + 2000;
  }
  if (esperandoTimeoutD2 && (millis() >= nextTimeoutD2)){
    enviar("5:2");
    nextTimeoutD2 = millis() + 2000;
  }
}

//[V3] actualizarOrbita: cada segundo calcula la nueva posicion del satelite
//parametros: ninguno.  resultado: ninguno
void actualizarOrbita(){
  unsigned long currentTime = millis();
  if (currentTime > nextUpdate){
    simulate_orbit(currentTime, 0, 0);
    nextUpdate = currentTime + MILLIS_BETWEEN_UPDATES;
  }
}

//setup: se ejecuta una vez al encender. Prepara las comunicaciones, los sensores y el servo
//parametros: ninguno.  resultado: ninguno
void setup() {
  Serial.begin(9600);
  mySerial.begin(9600);
  dht.begin();
  pinMode(led, OUTPUT);
  pinMode(trigPin1, OUTPUT);
  pinMode(echoPin1, INPUT);
  pinMode(trigPin2, OUTPUT);
  pinMode(echoPin2, INPUT);
  moverServo(angulo, 500);   //posicion inicial (0 grados)

  nextUpdate = MILLIS_BETWEEN_UPDATES;
  r = R_EARTH + ALTITUDE;
  real_orbital_period = 2 * PI * sqrt(pow(r, 3) / (G * M));
}

//loop: se repite sin parar. [V3] Ahora solo llama a las funciones, una por tarea,
//      y se lee como una lista de lo que hace el satelite
//parametros: ninguno.  resultado: ninguno
void loop() {
  enviarLatido();             //latido cada 2 s
  atenderOrdenes();           //ordenes que llegan de tierra
  leerTemperaturaHumedad();   //DHT11: leer, enviar y media
  apagarLed();                //LED verde 200 ms
  avisarFalloTH();            //alarma del DHT11
  leerDistancias();           //HC-SR04 y servo
  avisarFallosDistancia();    //alarmas de los HC-SR04
  actualizarOrbita();         //posicion del satelite
}